// Only the task 6 low-memory plan uses held-out repeated execution times.
double holdout[30];
#define SZC_STREAM_LIBRARY
#include <stream/sim.cpp>
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  assert(argc == 8);
  string root = argv[1], source = argv[2];
  int period = stoi(argv[3]), slots = stoi(argv[4]), rotation = stoi(argv[5]);
  ifstream in("reuse/evidence/static.txt"), trace("stream/evidence/" + source + ".txt"),
      timing(root + "/seconds.txt");
  for (double &v : holdout)
    timing >> v;
  assert(timing && trace);
  read_tensor_tables();
  snapshot();
  array<array<int, 13>, 5> masks{};
  double cost;
  for (int i = 0; i < 13; i++)
    for (int a = 0; a < 5; a++)
      in >> masks[a][i] >> cost;
  assert(in);
  vector<World> worlds;
  for (int offset : {-1, 0, 10, 20}) {
    for (string name : {"static8", "static_revoke", "warm0", "hint", "refresh", "refresh_step",
                        "revoke", "revoke_step"}) {
      bool fixed = name == "static8" || name == "warm0";
      bool step = name == "refresh_step" || name == "revoke_step";
      worlds.emplace_back((fixed || name == "static_revoke") ? MENU
                          : step                             ? STOP
                                                             : REPLAN,
                          0, 2., period);
      auto &w = worlds.back();
      w.variant = name;
      w.offset = offset;
      if (name == "static_revoke") {
        // Install a private copy of the registered incremental mask per dense trace user.
        w.revoke = true;
        w.memo.resize(source == "pai" ? 252 : 257);
        for (int u = 0; u < int(w.memo.size()); u++) {
          int f = (mix(u + 1931) % 13 + rotation) % 13;
          int q = f == 2 ? 2 : 0;
          w.memo[u][q] = {1000000000, masks[0][f] & ~catalog[f][0].base};
        }
      } else if (fixed)
        w.static_masks = &masks[name == "static8" ? 0 : 2];
      else {
        w.ttl = -1;
        w.greedy = step;
        w.hints = true;
        w.refresh = name != "hint";
        w.revoke = name == "revoke" || name == "revoke_step";
      }
    }
  }
  int submitted = drive(engine, trace, worlds, period, slots, rotation);
  ofstream out(argv[6]), detail(argv[7]);
  out << setprecision(14);
  for (auto &w : worlds) {
    out << source << ',' << period << ',' << slots << ',' << rotation << ',' << w.offset << ','
        << w.variant << ',' << submitted << ',' << w.delivered << ',' << w.spent << ',' << w.tests
        << ',' << w.boundary << ',' << w.failed << ',' << w.expanded << '\n';
    int total = 0;
    for (int u = 0; u < int(w.users.size()); ++u) {
      auto &person = w.users[u];
      total += person.served + person.lost;
      if (source == "hpc" && period == 600 && rotation == 10 && w.offset <= 0)
        detail << w.offset << ',' << w.variant << ',' << u << ','
               << (mix(u + 1931) % 13 + rotation) % 13 << ',' << person.served << ',' << person.lost
               << '\n';
    }
    assert(total == submitted);
  }
}
