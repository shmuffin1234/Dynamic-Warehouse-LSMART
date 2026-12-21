"""Install the Dynamic Warehouse hooks into a fresh pinned LSMART source tree."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent


def install(root):
    def replace(file, before, after):
        path = root / file
        text = path.read_text(encoding='utf-8')
        if text.count(before) != 1:
            raise ValueError('Wrong LSMART revision or already patched: ' + file + ' ' + before[:60])
        path.write_text(text.replace(before, after), encoding='utf-8')

    # One current goal. Keep it occupied through the planning window. Physical
    # service time is measured separately by the server, in ARGoS ticks.
    rhcr = 'planner/RHCR/src/SMARTSystem.cpp'
    for file in (rhcr, 'server/src/task_assigners/BasicTaskAssigner.cpp'):
        replace(file, 'No task file provided, using random tasks.',
                'No static streams. Dynamic Warehouse supplies goals at planning time.')
    replace(rhcr, '    initialize_solvers();',
            '    timestep = 0;\n    initialize_solvers();\n    solver.consider_task_wait = true;')
    replace('planner/RHCR/src/SIPP.cpp', '                        curr_goal = goal_location[curr->goal_id];',
            '                        if (curr->goal_id < (int)goal_location.size())\n'
            '                            curr_goal = goal_location[curr->goal_id];')
    # A service endpoint is terminal. If holding is infeasible in this
    # interval, SIPP must reach it later or PBS must change priorities.
    replace('planner/RHCR/src/SIPP.cpp', '        // expand the nodes',
            '''        if (consider_task_wait && curr->state.location == curr_goal.location)
            continue;
        // expand the nodes''')
    replace('planner/RHCR/src/ReservationTable.cpp',
            'while (std::get<0>(*interval_it) == curr_t_max)',
            'while (interval_it != all_intervals.end() && std::get<0>(*interval_it) == curr_t_max)')
    # On failure no usable RHCR path is assumed. Only PIBT runs on the server.
    replace(rhcr, '        solve();', '''        solve();
        if (this->rule_based_called) {
            json fallback = {{"success", false}, {"plan", vector<Path>(num_of_drives)},
                             {"stats", this->get_curr_stats()}};
            client.call("add_plan", fallback.dump());
            continue;
        }
        for (const auto &path : solver.solution)
            if (path.size() < (size_t)simulation_window)
                throw std::runtime_error("Short dynamic RHCR path");''')
    for file, goals in [(rhcr, 'this->goal_locations'), ('server/src/backup_planners/FailPolicy.cpp', 'goal_locations')]:
        replace(file, 'Task curr_goal = ' + goals + '[i][goal_id];',
                'const Task& curr_goal = ' + goals + '[i].front();')

    # Registration, the simulation clock, and controller acknowledgements all
    # run under the upstream RPC mutex. The existing static assigners remain.
    replace('server/src/server.cpp', 'rpc::server srv(port_number);',
            'rpc::server srv("127.0.0.1", port_number);')
    for key in ('curr', 'start_loc'):
        replace('server/src/task_assigners/BasicTaskAssigner.cpp',
                ', G.types[' + key + ']);', ', int(G.types[' + key + ']));')
    replace('server/src/task_assigners/BasicTaskAssigner.cpp',
            'this->next_goal_type[agent_id]);', 'int(this->next_goal_type[agent_id]));')
    header = 'server/inc/ExecutionManager.h'
    replace(header, 'class ExecutionManager {',
            '#include "WarehouseAssigner.h"\n\nclass ExecutionManager {')
    replace(header, '    bool flipped_coord = true;',
            '    shared_ptr<WarehouseAssigner> warehouse;\n    bool flipped_coord = true;')
    replace('server/inc/ADG.h', '    bool isTaskCompletionNode(int robot_id, int node_id);',
            '''    bool isTaskCompletionNode(int robot_id, int node_id);
    int actionTask(int robot, int node) const {
        return graph.at(robot).at(node).action.task_id;
    }''')
    em = 'server/src/ExecutionManager.cpp'
    replace(em, '        spdlog::info("Congested simulation detected, stopping the simulation!");',
            '        if (stop_at_congestion) spdlog::info("Stopping for congestion");')
    replace(em, '    if (this->task_assigner_type == "windowed") {',
            '''    if (this->task_assigner_type == "dynamic_warehouse") {
        warehouse = make_shared<WarehouseAssigner>(
            G, heuristic_table, screen, numRobots, seed, task_file,
            _vm["sim_window_timestep"].as<int>(), ticks_per_second, total_sim_step_tick);
        task_assigner = warehouse;
    } else if (this->task_assigner_type == "windowed") {''')
    replace(em, '    this->curr_tick++;',
            '    this->curr_tick++;\n    if (warehouse) warehouse->advance(curr_tick);')
    replace(em, '    bool status_update = this->adg->updateFinishedNode(agent_id, node_ID);',
            '''    const bool fresh = node_ID > adg->finished_node_idx.at(agent_id);
    bool status_update = this->adg->updateFinishedNode(agent_id, node_ID);
    if (warehouse && fresh && status_update && adg->isTaskCompletionNode(agent_id, node_ID)) {
        const auto pos = adg->getActionGoal(agent_id, node_ID);
        warehouse->acknowledge(agent_id, adg->actionTask(agent_id, node_ID),
                               G.getCellId(int(pos.second), int(pos.first)), node_ID);
    }''')
    replace(em, '    // Convert raw plan to points',
            '    if (warehouse) warehouse->checkPlan(new_plan, success);\n\n    // Convert raw plan to points')
    replace(em, '    // Unwrap and add planner stats to results',
            '''    if (warehouse) result["dynamic_warehouse"] = warehouse->finish();
    // Unwrap and add planner stats to results''')
    # Avoid materialising millions of unreported robot path tuples on shutdown.
    adg = 'server/src/ADG.cpp'
    # An idle robot 0 does not mean that the graph is uninitialized. Skipping
    # all samples in that case can cause a zero denominator during saveStats.
    replace(adg, 'if (graph.empty() || graph[0].empty()) {', 'if (graph.empty()) {')
    replace(adg, 'this->stats_per_tick.portion_idle_robots.size();',
            'std::max<size_t>(1, this->stats_per_tick.portion_idle_robots.size());')
    replace(adg, '''            robot_paths[k].push_back({action.goal.second, action.goal.first,
                                      action.orientation, action.task_id});''', '')
    replace(em, 'stats << result.dump(4);', 'stats << result.dump();')
    for name in ('WarehouseAssigner.h', 'WarehouseAssigner.cpp', 'Dispatch.h'):
        shutil.copyfile(HERE / name, root / 'server' / ('src' if name.endswith('.cpp') else 'inc') / name)


if __name__ == '__main__':
    install(Path(sys.argv[1]))
