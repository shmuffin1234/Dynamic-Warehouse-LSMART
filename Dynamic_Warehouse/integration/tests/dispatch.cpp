// Portable regression for the actual server state machine. No simulated motion.
#include "../Dispatch.h"
#include <cassert>
#include <sstream>
using namespace warehouse;

int main() {
    std::istringstream input("2 10 200 2 3 4\n"
                             "2 1 10 50 0\n2 2 10 51 1\n2 3 11 51 0\n8 4 12 52 1\n");
    std::ostringstream output;
    Dispatch d(input, output, 2, 10, 200);
    auto distance = [](int i, int goal) { return i == 1 && goal == 10 ? 0 : 1; };
    d.advance(1);
    d.assign(distance);
    assert(d.assigned == 0 && d.robot(1).goal(17) == 17);
    d.advance(2);
    d.assign(distance);
    assert(d.released == 3 && d.assigned == 2);
    assert(d.robot(1).job.id == 2 && d.robot(0).job.id == 3);
    d.advance(3);
    d.assign(distance); // A new planning request must not imply arrival.
    assert(d.robot(1).task() == 4 && d.picked == 0);
    bool rejected = false;
    try { d.acknowledge(1, 5, 10, 6); } catch (const std::runtime_error&) { rejected = true; }
    assert(rejected);
    d.acknowledge(1, 4, 10, 7);
    d.advance(4);
    assert(d.picked == 0 && d.robot(1).task() == -1);
    d.acknowledge(0, 6, 11, 8);
    d.advance(5);
    d.assign(distance);
    assert(d.picked == 1 && d.robot(1).task() == 5);
    d.advance(6);
    d.assign(distance);
    assert(d.robot(0).stage == Stage::Loaded && d.robot(0).goal(-1) == 11);
    d.acknowledge(1, 5, 51, 13);
    d.advance(7);
    d.assign(distance);
    assert(d.completed == 0 && d.released == 3);
    d.advance(8);
    assert(d.released == 4 && d.assigned == 2);
    d.advance(9);
    d.assign(distance);
    assert(d.completed == 1 && d.robot(0).task() == 7 && d.robot(1).job.id == 4);
    assert(output.str().find("9,complete,2,1,51,-1") != std::string::npos);
    for (int t = 10; t <= 200; ++t) d.advance(t);
    d.finish();
    assert(d.completed == 1); // No automatic completion at the horizon.
    bool backward = false;
    try { d.advance(199); } catch (const std::runtime_error&) { backward = true; }
    assert(backward);
}
