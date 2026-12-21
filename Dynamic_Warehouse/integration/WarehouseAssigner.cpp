#include "WarehouseAssigner.h"

WarehouseAssigner::WarehouseAssigner(const SMARTGrid& grid, shared_ptr<HeuristicTableBase> h,
        int screen, int fleet, int seed, const string& file, int horizon, int tps, int ticks)
    : BasicTaskAssigner(grid, h, screen, fleet, seed), window(horizon), feed(file),
      events("events.csv"), plans("plans.csv"), dispatch(feed, events, fleet, tps, ticks) {
    if (!plans || !events) throw std::runtime_error("Cannot open warehouse outputs");
    plans << "request_tick,return_tick,solver,accepted_states,turnaround_ms\n";
}

void WarehouseAssigner::updateStartsAndGoals(vector<tuple<double, double, int>>& positions,
                                              set<int> at_cut) {
    // A cut can be ahead of actual execution. Only suppress a second station
    // action for a committed leg. Never start service from this set.
    committed.insert(at_cut.begin(), at_cut.end());
    const bool first = home.empty();
    for (int i = 0; i < num_of_agents; ++i) {
        auto [row, col, ori] = positions.at(i);
        starts[i] = State(G.getCellId(int(row), int(col)), 0, G.ORI_SMART_TO_RHCR.at(ori));
        if (first) home.push_back(starts[i].location);
    }
    dispatch.assign([&](int i, int site) { return heuristic_table->get(site, starts[i].location); });
    for (int i = 0; i < num_of_agents; ++i) {
        const auto& r = dispatch.robot(i);
        const int cell = r.goal(home[i]);
        const int id = committed.count(r.task()) ? -1 : r.task();
        if (cell < 0 || cell >= G.size() ||
            (G.types[cell] != CellType::ENDPOINT && G.types[cell] != CellType::WORKSTATION))
            throw std::runtime_error("Target is not a warehouse endpoint");
        // A single goal, padded in MAPF time only. A home or hold is not work.
        goal_locations[i] = {Task(cell, -1, window, 0, i, -1, false, false, id)};
    }
    request_tick = dispatch.tick;
    request = std::chrono::steady_clock::now();
}

void WarehouseAssigner::checkPlan(vector<vector<UserState>>& paths, bool success) {
    // Validate both RHCR and fallback output before it reaches the ADG.
    if ((int)paths.size() != num_of_agents) throw std::runtime_error("Wrong plan size");
    vector<int> prev(num_of_agents), next(num_of_agents);
    vector<bool> arrived(num_of_agents, false);
    int accepted = window;
    for (int t = 0; t < window; ++t) {
        set<int> occupied;
        set<pair<int,int>> moves;
        bool leaving = false;
        for (int i = 0; i < num_of_agents; ++i) {
            const auto& goal = goal_locations[i].front();
            auto [row, col, time, task] = paths.at(i).at(t);
            int cell = G.getCellId(row, col);
            if (cell < 0 || cell >= G.size() || G.types[cell] == CellType::OBSTACLE ||
                G.getRowCoordinate(cell) != row || G.getColCoordinate(cell) != col ||
                time != t || (t == 0 ? cell != starts[i].location :
                G.get_Manhattan_distance(prev[i], cell) > 1) ||
                !occupied.insert(cell).second || (t && moves.count({cell, prev[i]})))
                throw std::runtime_error("Invalid warehouse MAPF step");
            if (t) moves.insert({prev[i], cell});
            if (arrived[i] && goal.location != cell) leaving = true;
            const bool first = !arrived[i] && goal.location == cell;
            if (task != (first ? goal.id : -1)) throw std::runtime_error("Wrong MAPF task id");
            if (first) arrived[i] = true;
            next[i] = cell;
        }
        if (leaving) {
            // A joint prefix is still collision free. Trimming just one robot
            // could send another one into a held cell.
            accepted = t;
            for (auto& path : paths) path.resize(t);
            ++trimmed;
            break;
        }
        prev.swap(next);
    }
    const auto ms = std::chrono::duration<double, std::milli>(
        std::chrono::steady_clock::now() - request).count();
    ++rounds;
    if (!success) ++fallback;
    plans << request_tick << ',' << dispatch.tick << ',' << (success ? "RHCR" : "PIBT")
          << ',' << accepted << ',' << ms << '\n';
    if (rounds % 50 == 0) plans.flush();
}

json WarehouseAssigner::finish() {
    dispatch.finish();
    plans.flush();
    if (!plans) throw std::runtime_error("Failed to write plan trace");
    return {{"ticks", dispatch.tick}, {"released", dispatch.released}, {"assigned", dispatch.assigned},
            {"picked", dispatch.picked}, {"completed", dispatch.completed}, {"plans", rounds},
            {"fallbacks", fallback}, {"trimmed", trimmed}};
}
