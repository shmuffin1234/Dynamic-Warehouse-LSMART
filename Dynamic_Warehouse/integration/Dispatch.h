#pragma once
// Clocked fulfilment state, independent of the planner and of ARGoS.
// All times are integer simulator ticks. The feed never contains robot IDs.
#include <algorithm>
#include <deque>
#include <istream>
#include <map>
#include <ostream>
#include <stdexcept>
#include <tuple>
#include <vector>

namespace warehouse {
struct Job {
    int id = -1, pickup = -1, drop = -1;
    bool priority = false;
};
enum class Stage { Free, ToPickup, Picking, Loaded, ToDrop, Dropping };
struct Robot {
    Job job;
    Stage stage = Stage::Free;
    int until = 0;
    int goal(int home) const {
        if (stage == Stage::Free) return home;
        return stage == Stage::ToDrop || stage == Stage::Dropping ? job.drop : job.pickup;
    }
    int task() const {
        if (stage == Stage::ToPickup) return job.id * 2;
        if (stage == Stage::ToDrop) return job.id * 2 + 1;
        return -1;
    }
};

class Dispatch {
    std::istream& feed;
    std::ostream& events;
    int pickup_ticks, drop_ticks, remaining, next_tick = -1, last_id = 0;
    std::vector<Robot> robots;
    std::deque<Job> pending[2];
    std::deque<int> loaded;
    std::map<int, int> owners;

    void event(const char* name, int id, int agent, int cell, int node = -1) {
        events << tick << ',' << name << ',' << id << ',' << agent << ',' << cell
               << ',' << node << '\n';
        if (!events) throw std::runtime_error("Failed to write warehouse events");
    }
    void readClock() {
        // Peek at only the next timestamp, never at the future order marks.
        if (remaining && (!(feed >> next_tick) || next_tick < tick))
            throw std::runtime_error("Invalid order clock");
    }

public:
    int tick = 0, released = 0, assigned = 0, picked = 0, completed = 0;
    Dispatch(std::istream& input, std::ostream& output, int fleet, int tps, int horizon)
        : feed(input), events(output), robots(fleet) {
        int n, hz, end;
        if (!(feed >> n >> hz >> end >> pickup_ticks >> drop_ticks >> remaining) ||
            n != fleet || hz != tps || end != horizon || remaining < 0 ||
            pickup_ticks <= 0 || drop_ticks <= 0)
            throw std::runtime_error("Invalid warehouse feed header");
        events << "tick,event,order_id,robot,cell,node\n";
        readClock();
        advance(0);
    }
    const Robot& robot(int i) const { return robots.at(i); }

    void advance(int now) {
        if (now < tick || now > tick + 1) throw std::runtime_error("Warehouse clock gap");
        tick = now;
        while (remaining && next_tick <= tick) {
            Job j;
            if (!(feed >> j.id >> j.pickup >> j.drop >> j.priority) ||
                j.id <= last_id || j.id > 1000000000 || j.pickup == j.drop)
                throw std::runtime_error("Invalid warehouse order");
            last_id = j.id;
            pending[j.priority].push_back(j);
            event("release", j.id, -1, j.pickup);
            ++released;
            --remaining;
            readClock();
        }
        for (int i = 0; i < (int)robots.size(); ++i) {
            auto& r = robots[i];
            if (r.until != tick) continue;
            if (r.stage == Stage::Picking) {
                event("pickup", r.job.id, i, r.job.pickup);
                ++picked;
                r.stage = Stage::Loaded;
                loaded.push_back(i);
            } else if (r.stage == Stage::Dropping) {
                event("complete", r.job.id, i, r.job.drop);
                owners.erase(r.job.drop);
                ++completed;
                r = Robot{};
            }
        }
        if (tick % 100 == 0) events.flush();
    }

    // Called only on a newly acknowledged controller station action.
    void acknowledge(int agent, int task, int cell, int node) {
        auto& r = robots.at(agent);
        if (task < 0 || r.task() != task || r.goal(-1) != cell || owners.at(cell) != agent)
            throw std::runtime_error("Unexpected warehouse acknowledgement");
        const bool pickup = r.stage == Stage::ToPickup;
        event(pickup ? "at_pickup" : "at_drop", r.job.id, agent, cell, node);
        r.stage = pickup ? Stage::Picking : Stage::Dropping;
        r.until = tick + (pickup ? pickup_ticks : drop_ticks);
    }

    template<class Distance> void assign(Distance distance) {
        // Loaded robots get first claim on a free delivery cell. Until then
        // they hold their pickup. Each leg has only one live owner.
        for (auto it = loaded.begin(); it != loaded.end();) {
            int i = *it;
            auto& r = robots[i];
            if (owners.count(r.job.drop)) { ++it; continue; }
            owners.erase(r.job.pickup);
            owners[r.job.drop] = i;
            r.stage = Stage::ToDrop;
            event("dispatch_drop", r.job.id, i, r.job.drop);
            it = loaded.erase(it);
        }
        std::vector<int> free;
        for (int i = 0; i < (int)robots.size(); ++i)
            if (robots[i].stage == Stage::Free) free.push_back(i);
        // Priority, then release order. A busy pickup blocks just that site.
        for (int p : {1, 0}) {
            auto& queue = pending[p];
            for (auto it = queue.begin(); it != queue.end() && !free.empty();) {
                const Job& job = *it;
                if (owners.count(job.pickup)) { ++it; continue; }
                auto best = std::min_element(free.begin(), free.end(), [&](int a, int b) {
                    return distance(a, job.pickup) < distance(b, job.pickup);
                });
                int i = *best;
                free.erase(best);
                owners[job.pickup] = i;
                robots[i] = Robot{job, Stage::ToPickup, 0};
                event("assign", job.id, i, job.pickup);
                ++assigned;
                it = queue.erase(it);
            }
        }
    }
    void finish() {
        events.flush();
        if (remaining || !events) throw std::runtime_error("Incomplete warehouse stream");
    }
};
}  // namespace warehouse
