#pragma once
#include <chrono>
#include "task_assigners/BasicTaskAssigner.h"
#include "Dispatch.h"

class WarehouseAssigner final : public BasicTaskAssigner {
    int window;
    std::ifstream feed;
    std::ofstream events, plans;
    warehouse::Dispatch dispatch;
    vector<int> home;
    set<int> committed;
    int rounds = 0, fallback = 0, trimmed = 0, request_tick = 0;
    std::chrono::steady_clock::time_point request;
public:
    WarehouseAssigner(const SMARTGrid&, shared_ptr<HeuristicTableBase>, int, int,
                      int, const string&, int, int, int);
    void advance(int tick) { dispatch.advance(tick); }
    void acknowledge(int agent, int task, int cell, int node) {
        dispatch.acknowledge(agent, task, cell, node);
    }
    void updateStartsAndGoals(vector<tuple<double, double, int>>&, set<int>) override;
    void checkPlan(vector<vector<UserState>>&, bool);
    json finish();
};
