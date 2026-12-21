#define SZC_STREAM_LIBRARY
#include <stream/sim.cpp>
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  assert(argc == 10);
  string root = argv[1], src = argv[2], prefix = argv[6];
  int period = stoi(argv[3]), slots = stoi(argv[4]), rotation = stoi(argv[5]), card = stoi(argv[7]);
  int cooldown = stoi(argv[8]), span = stoi(argv[9]);
  ifstream in(root + "/tables.txt"), trace("stream/evidence/" + src + ".txt");
  for (auto &p : plans)
    in >> p.base >> p.initial >> p.extra >> p.forecast;
  for (auto &gpu : sampled)
    for (auto &c : gpu)
      for (auto &ph : c)
        for (auto &f : ph)
          for (auto &v : f)
            in >> v.duration >> v.mask;
  assert(in && trace);
  vector<World> worlds;
  ofstream out(prefix + ".csv"), detail, people(prefix + ".users");
  bool audit =
      card == 3 && rotation == 0 && period == 60 && src == "pai" && cooldown == 8 && span == 32;
  if (audit) {
    detail.open(prefix + ".log");
    detail << setprecision(14)
           << "priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  for (int c = 0; c < 2; c++)
    for (auto arm : {FROZEN, PASSIVE, TIMER, ACTIVE, STEP, OBSERVE, HYBRID, DEMAND}) {
      worlds.emplace_back(STOP, 0, 2., period);
      auto &w = worlds.back();
      w.arm = arm;
      w.condition = c;
      w.card = card;
      w.wait = cooldown;
      w.span = span;
      w.variant = (c ? "dynamic/" : "fixed/") + names[arm];
      if (audit)
        w.log = &detail;
    }
  int submitted = drive(engine, trace, worlds, period, slots, rotation);
  out << setprecision(14);
  for (auto &w : worlds) {
    stringstream key;
    key << src << ',' << period << ',' << slots << ',' << rotation << ',' << card << ',' << cooldown
        << ',' << span << ',' << (w.condition ? "dynamic" : "fixed") << ',' << names[w.arm];
    int total = 0;
    for (int u = 0; u < int(w.users.size()); u++) {
      auto &t = w.users[u];
      total += t.served + t.lost;
      people << key.str() << ',' << u << ',' << t.served << ',' << t.lost << '\n';
    }
    assert(total == submitted);
    out << key.str() << ',' << submitted << ',' << w.delivered << ',' << w.p95() << ',' << w.spent
        << ',' << w.ticks << ',' << w.rounds << ',' << (w.arm == DEMAND ? 0 : w.choices) << ','
        << w.late << ',' << w.executed << ',' << w.failed << ',' << w.revoked << ',' << w.reopened
        << ',' << w.probe_ok << ',' << w.by_test << ',' << w.probed_failures << ',' << w.wins << ','
        << w.selected;
    for (int j = 0; j < 3; j++)
      out << ',' << w.phase_hits[j] << ',' << w.phase_misses[j];
    for (int f : {2, 6, 11})
      out << ',' << w.task_misses[f] << ',' << w.task_tests[f];
    out << '\n';
  }
}
