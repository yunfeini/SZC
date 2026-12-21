// Two experimental service lanes. Each world owns its lanes. Wakeups use measured durations.
#include <simgrid/s4u.hpp>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

namespace sg = simgrid::s4u;
struct Job {
    int lane;
    double duration;
    double start = -1;
    double finish = -1;
};
struct Pair {
    double opening;
    Job a, b;
    bool b_first;
};
void execute(Job& j) {
    j.start = sg::Engine::get_clock();
    sg::this_actor::sleep_for(j.duration);
    j.finish = sg::Engine::get_clock();
}
int main(int argc, char** argv) {
    sg::Engine engine(&argc, argv);
    if (argc != 2) return 2;
    engine.load_platform(argv[1]);
    sg::Host* host[] = {engine.host_by_name("cpu"), engine.host_by_name("gpu")};
    size_t count;
    if (!(std::cin >> count) || count > 4096) return 3;
    std::vector<Pair> pairs(count);
    for (auto& p : pairs) {
        if (!(std::cin >> p.opening >> p.a.lane >> p.a.duration >> p.b.lane >> p.b.duration >> p.b_first))
            return 4;
        if (p.opening < 0 || p.a.duration <= 0 || p.b.duration <= 0 ||
            p.a.lane < 0 || p.a.lane > 1 || p.b.lane < 0 || p.b.lane > 1) return 5;
        if (p.a.lane == p.b.lane) {
            sg::Actor::create("serial", host[p.a.lane], [&p] {
                sg::this_actor::sleep_until(p.opening);
                execute(p.b_first ? p.b : p.a);
                execute(p.b_first ? p.a : p.b);
            });
        } else {
            sg::Actor::create("A", host[p.a.lane], [&p] {
                sg::this_actor::sleep_until(p.opening);
                execute(p.a);
            });
            sg::Actor::create("B", host[p.b.lane], [&p] {
                sg::this_actor::sleep_until(p.opening);
                execute(p.b);
            });
        }
    }
    engine.run();
    std::cout << std::setprecision(16);
    for (const auto& p : pairs)
        std::cout << p.a.start << ' ' << p.a.finish << ' ' << p.b.start << ' ' << p.b.finish << '\n';
}
