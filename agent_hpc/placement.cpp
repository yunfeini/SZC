// Single-node gang jobs. SimGrid drives arrivals and timed completion events.
// Each duration is an empirical profile, with jitter drawn in start order.
#include <simgrid/s4u.hpp>
#include <algorithm>
#include <iomanip>
#include <iostream>
#include <queue>
#include <string>
#include <vector>

namespace sg = simgrid::s4u;

int main(int argc, char** argv) {
  sg::Engine engine(&argc, argv);
  if (argc != 5) return 2;
  engine.load_platform(argv[1]);
  int nodes = std::stoi(argv[2]), width = std::stoi(argv[3]);
  bool edf = std::string(argv[4]) == "edf";
  std::vector<sg::Host*> hosts;
  std::vector<int> available;
  for (int i = 0; i < nodes; ++i) {
    hosts.push_back(engine.host_by_name("n" + std::to_string(i)));
    available.push_back(hosts.back()->get_core_count());
  }
  std::vector<double> arrival, deadline, service;
  double a, d, t;
  while (std::cin >> a >> d >> t) {
    arrival.push_back(a);
    deadline.push_back(d);
    service.push_back(t);
  }
  using Key = std::pair<double, size_t>;
  std::priority_queue<Key, std::vector<Key>, std::greater<Key>> pending;
  size_t started = 0, done = 0, ontime = 0, peak = 0;
  double busy = 0;
  std::function<void()> schedule = [&] {
    while (!pending.empty()) {
      auto it = std::find_if(available.begin(), available.end(), [=](int x){return x >= width;});
      if (it == available.end()) return;
      int node = it - available.begin();
      auto job = pending.top().second;
      pending.pop();
      *it -= width;
      double runtime = service.at(started++);
      busy += width * runtime;
      peak = std::max(peak, started - done);
      sg::Actor::create("fds", hosts[node], [&, node, job, runtime] {
        sg::this_actor::sleep_for(runtime);
        available[node] += width;
        ++done;
        if (sg::Engine::get_clock() <= deadline[job]) ++ontime;
        schedule();
      });
    }
  };
  sg::Actor::create("submit", hosts.at(0), [&] {
    for (size_t i = 0; i < arrival.size(); ++i) {
      sg::this_actor::sleep_until(arrival[i]);
      pending.emplace(edf ? deadline[i] : arrival[i], i);
      schedule();
    }
  });
  engine.run();
  if (done == 0 || done != arrival.size()) return 3;
  std::cout << std::setprecision(16) << done << " " << peak << " " << ontime << " "
            << busy << " " << sg::Engine::get_clock() << "\n";
}
