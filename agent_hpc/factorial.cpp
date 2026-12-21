// SimGrid S4U replay. Each policy has its own capacity ledger. Actors sleep
// for profiled durations, so sharing the virtual clock creates no interference.
#include <simgrid/s4u.hpp>
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <deque>
#include <iomanip>
#include <iostream>
#include <memory>
#include <numeric>
#include <string>
#include <vector>
namespace sg = simgrid::s4u;
using namespace std;
constexpr int N = 4, nodes = 16;
constexpr double share[] = {2, 1, 1};
struct Mode { int width; double wall, sigma; };
struct Session {
  double arrival;
  int tenant, k[2];
  double z[2][N];
};
struct Round {
  int sent = 0, returned = 0;
  bool closed = false;
};
vector<Mode> modes;
vector<Session> trace;
vector<sg::Host*> hosts;
double now() { return sg::Engine::get_clock(); }

double p95(vector<double> samples) {
  assert(!samples.empty());
  sort(samples.begin(), samples.end());
  return samples[ceil(0.95 * samples.size()) - 1];
}

struct World {
  string label;
  int fixed; // zero selects online width
  bool gate, use_k_for_width;
  vector<Round> rounds;
  array<deque<int>, 3> queue;
  array<double, 3> charged{};
  array<vector<double>, 3> by_tenant;
  array<int, nodes> free{};
  int ready = 0, excess = 0, started = 0, ended = 0, hits = 0, useful = 0;
  double cost = 0, unused = 0, widths = 0, last_end = 0;
  vector<double> latency;
  bool dispatching = false;

  World(string name, int w, bool limit, bool visible, int background)
    : label(name), fixed(w), gate(limit), use_k_for_width(visible), rounds(2*trace.size()) {
    for (int i=0; i<nodes; ++i)
      free[i] = hosts[i]->get_core_count() - (i < background ? 35 : 0);
  }
  int demand(int id) const {
    return gate ? trace[id/2].k[id%2] : N;
  }
  void release(int id) {
    assert(id%2 == 0 || rounds[id-1].closed);
    queue[trace[id/2].tenant].push_back(id);
    ready += demand(id);
    excess += N-demand(id);
    dispatch();
  }
  // Only the runtime checks the true completion condition for blind policies.
  void finish(int id, int node, int width, double duration) {
    ++ended;
    free[node] += width;
    assert(free[node] <= hosts[node]->get_core_count());
    auto& state = rounds[id];
    const auto& s = trace[id/2];
    bool next = false;
    if (state.closed) {
      unused += width*duration;
    } else {
      ++useful;
      if (++state.returned == s.k[id%2]) {
        state.closed = true;
        ready -= demand(id)-state.sent; // withdraw queued surplus
        if (id%2 == 0) next = true;
        else {
          double elapsed = now()-s.arrival;
          latency.push_back(elapsed);
          by_tenant[s.tenant].push_back(elapsed);
          hits += elapsed <= 1350;
        }
      }
    }
    last_end = now();
    dispatch();
    if (next) {
      sg::this_actor::sleep_for(1.0);
      release(id+1);
    }
  }
  void dispatch() {
    if (dispatching) return;
    dispatching = true;
    while (ready > 0) {
      int tenant = -1;
      for (int t=0; t<3; ++t) {
        auto& q = queue[t];
        while (!q.empty() && rounds[q.front()].closed) q.pop_front();
        if (!q.empty() && (tenant < 0 || charged[t]/share[t] < charged[tenant]/share[tenant]))
          tenant = t;
      }
      assert(tenant >= 0);
      int id = queue[tenant].front();
      Round& state = rounds[id];
      // Compare only measured modes. Select fastest mode that can start the
      // current backlog at that uniform width. Under saturation use minimum work.
      int pressure = ready + (use_k_for_width ? 0 : excess);
      const Mode* choice = nullptr;
      for (auto& m : modes) {
        if (fixed && m.width != fixed) continue;
        int capacity = 0;
        for (int f : free) capacity += f/m.width;
        if (capacity >= (fixed ? 1 : pressure) && (!choice || m.wall < choice->wall))
          choice = &m;
      }
      if (!choice && !fixed && *max_element(free.begin(),free.end()) > 0)
        choice = &modes.front(); // one slot
      if (!choice) break;
      int w = choice->width, node = -1;
      for (int i=0; i<nodes; ++i)
        if (free[i] >= w && (node < 0 || free[i] < free[node])) node = i;
      assert(node >= 0 && !state.closed && state.sent < demand(id));
      free[node] -= w;
      charged[tenant] += w * choice->wall;
      int call = state.sent++;
      --ready;
      if (state.sent == demand(id)) {
        excess -= N-demand(id);
        queue[tenant].pop_front();
      }
      double runtime = choice->wall * exp(choice->sigma * trace[id/2].z[id%2][call]);
      ++started;
      widths += w;
      cost += w*runtime;
      sg::Actor::create("call", hosts[node], [this,id,node,w,runtime] {
        sg::this_actor::sleep_for(runtime);
        finish(id,node,w,runtime);
      });
    }
    dispatching = false;
  }
  void report(int background) {
    double n = trace.size(), worst = 0;
    int required = 0;
    for (auto& s : trace) required += s.k[0]+s.k[1];
    assert(ready == 0 && excess == 0 && ended == started && useful == required);
    assert(!gate || started == required);
    assert(latency.size() == trace.size());
    for (int i=0; i<nodes; ++i)
      assert(free[i] == hosts[i]->get_core_count() - (i < background ? 35 : 0));
    for (auto& sample : by_tenant) worst = max(worst,p95(sample));
    cout << setprecision(12) << label << ',' << n << ',' << required << ',' << started
         << ',' << hits/n << ',' << accumulate(latency.begin(),latency.end(),0.0)/n
         << ',' << p95(latency) << ',' << worst << ',' << cost/(3600*n) << ','
         << unused/cost << ',' << widths/started << ',' << last_end/3600;
    for (auto& sample : by_tenant) cout << ',' << p95(sample);
    cout << '\n';
  }
};

int main(int argc, char** argv) {
  sg::Engine engine(&argc,argv);
  engine.load_platform(argv[1]);
  for (int i=0; i<nodes; ++i) hosts.push_back(engine.host_by_name("n"+to_string(i)));
  int count, background, sweep;
  cin >> count >> background >> sweep;
  modes.resize(8);
  for (auto& m : modes) cin >> m.width >> m.wall >> m.sigma;
  assert(modes.front().width == 1);
  trace.resize(count);
  for (auto& s : trace) {
    cin >> s.arrival >> s.tenant >> s.k[0] >> s.k[1];
    for (auto& turn : s.z) for (double& z : turn) cin >> z;
  }
  assert(cin);
  vector<unique_ptr<World>> worlds;
  auto run = [&](string name, int w, bool gate, bool visible) {
    worlds.emplace_back(new World(name,w,gate,visible,background));
    sg::Actor::create("input",hosts[0],[p=worlds.back().get()] {
      for (size_t i=0; i<trace.size(); ++i) {
        sg::this_actor::sleep_until(trace[i].arrival);
        p->release(2*i);
      }
    });
  };
  for (auto& m : modes) if (sweep || m.width == 16) {
    run("A"+to_string(m.width),m.width,false,false);
    run("C"+to_string(m.width),m.width,true,false);
  }
  run("B",0,false,false);
  run("D",0,true,true);
  run("cap",0,true,false);
  engine.run();
  for (auto& p : worlds) p->report(background);
}
