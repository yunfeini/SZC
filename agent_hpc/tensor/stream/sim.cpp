// SimGrid supplies the event clock. The trace driver alone sees the next arrival.
#include <simgrid/s4u.hpp>
#include <cstdint>
#include <numeric>
#define SZC_BATCH_ONLY
#include "../negotiate/replay.cpp"
namespace sg = simgrid::s4u;
using U = uint64_t;
U mix(U x) {
  x += 0x9e3779b97f4a7c15ULL;
  x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
  x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
  return x ^ (x >> 31);
}
struct Job {
  int id, time, user;
};
struct Tenant {
  int served = 0, lost = 0;
};
struct Action {
  Bundle initial, chosen, valid;
  double charge = 0;
  int stale = 0;
  string mode = "off";
};
enum Rule { MENU, BLIND, STOP, BACKUP, REPLAN, GATE_B, GATE_R, FIXED, QUOTA, OUTSIDE, FOUR };
const string labels[] = {"menu",        "direct", "stop",  "backup",  "replan", "gate_backup",
                         "gate_replan", "fixed",  "quota", "outside", "four"};

// Return only plans which have finished within this epoch. No carry-over rights.
Action ask(Batch &b, int trial, Rule rule, double balance, bool greedy) {
  Action result;
  if (rule == MENU || balance < 16 || b.pool.empty() || b.net.start.free.none())
    return result;
  if (rule == GATE_B || rule == GATE_R) {
    rule = balance >= 24 && b.z.n >= 2 ? (rule == GATE_B ? BACKUP : REPLAN) : STOP;
  }
  auto first = b.solve(greedy, 8).keys;
  if (first.empty())
    return result;
  result.initial = first;
  result.mode = labels[rule];
  Bundle final, backup;
  if (rule == BACKUP || rule == FOUR)
    backup = b.solve(greedy, 8, {}, first).keys;
  vector<Update> feedback;
  double barrier = 0.;
  if (rule == BLIND)
    final = first;
  else {
    for (Key k : first) {
      auto u = b.check(trial, k, CPU);
      assert(u.spent <= 8);
      result.charge += u.spent;
      feedback.push_back(u);
      if (rule != STOP)
        barrier = max(barrier, u.spent);
    }
    if (rule == REPLAN)
      final = b.solve(greedy, 8 - barrier, feedback).keys;
    else if (rule >= FIXED) {
      Bundle permit;
      for (auto &p : b.pool) {
        bool incumbent = any_of(first.begin(), first.end(), [&](Key k) { return k.id == p.id; });
        bool chosen = any_of(first.begin(), first.end(), [&](Key k) { return same(k, p); });
        bool spare = any_of(backup.begin(), backup.end(), [&](Key k) { return k.id == p.id; });
        if (chosen || (rule == QUOTA && incumbent) || (rule == OUTSIDE && !incumbent) ||
            (rule == FOUR && (incumbent || spare)))
          permit.push_back(p);
      }
      final = b.solve(greedy, 8 - barrier, feedback, {}, &permit).keys;
    } else {
      for (auto u : feedback) {
        if (u.mask && u.remaining + (rule == STOP ? u.spent : barrier) <= 8 &&
            b.replace(u.k, u.mask, 0).volume)
          final.push_back(u.k);
      }
      for (Key k : backup)
        if (final.size() < first.size() && pub[1][b.z.profile[k.id]][k.q].forecast <= 8 - barrier)
          final.push_back(k);
    }
  }
  result.chosen = final;
  // Only here can a selected offer reveal its actual duration and additional edges.
  for (Key k : final) {
    auto &f = measured[trial][1][b.z.profile[k.id]][k.q];
    assert(f.cpu > 0);
    double left = Batch::work(f), ttl = 8 - barrier;
    for (auto u : feedback)
      if (same(k, u.k)) {
        left -= u.spent;
        if (rule == STOP)
          ttl = 8 - u.spent;
      }
    result.charge += min(left, ttl);
    if (left > ttl)
      ++result.stale;
    else if (f.actual)
      result.valid.push_back(k);
  }
  assert(result.charge <= 16 + 1e-8 && final.size() <= 2);
  return result;
}
// Optional per-application service check. Only consulted after a placement is committed.
// Entry 0 covers the registered menu, entries 1..3 the three negotiated quota classes.
using Acceptance = array<array<array<int, 4>, 13>, 3>;
struct World {
  const Acceptance *acceptance = nullptr;
  const array<int, 13> *static_masks = nullptr;
  string variant;
  int failed = 0;
  bool greedy = false;

  Rule rule;
  int fair;
  double rate, credit = 32, spent = 0;
  int previous = -1, ticks = 0, wins = 0, late = 0, rounds = 0, choices = 0, changed = 0,
      shortage = 0, waited = 0;
  int multi = 0, maximum = 0, strict = 0, possible = 0, selected = 0, hit = 0, delivered = 0,
      cooperative = 0;
  vector<Job> q;
  vector<Tenant> users;
  vector<int> latency;
  ofstream *log = nullptr;
  string name() const {
    return string(fair == 2 ? "age" : fair ? "fair" : "fifo") + "," + labels[rule];
  }
  World(Rule arm, int priority, double recharge, int period)
      : rule(arm), fair(priority), rate(recharge), latency(2 * (period * 3 + 25)) {}
  void arrive(const Job &j) {
    if (j.user >= int(users.size()))
      users.resize(j.user + 1);
    q.push_back(j);
  }
  void dispatch(int tick, int period, int slots, int rotation) {
    if (q.empty())
      return;
    int now = tick * period;
    assert(abs(sg::Engine::get_clock() - now) < 1e-5);
    if (previous >= 0)
      credit = min(32., credit + (tick - previous) * rate);
    previous = tick;
    if (fair)
      sort(q.begin(), q.end(), [&](const Job &a, const Job &b) {
        if (fair == 2 && a.time / period != b.time / period)
          return a.time < b.time;
        const auto &x = users[a.user];
        const auto &y = users[b.user];
        long long u = (x.served + 1LL) * (y.served + y.lost + 2LL),
                  v = (y.served + 1LL) * (x.served + x.lost + 2LL);
        return u == v ? a.id < b.id : u < v;
      });
    Queue z;
    z.t = tick;
    z.k = slots;
    z.n = 0;
    z.r = min(128, int(q.size()));
    vector<int> user;
    U seed = U(tick) * 1000003;
    int trial = mix(seed + 421) % 3;
    for (int j = 0; j < slots; ++j)
      z.slot[j] = mix(seed + j) % 18;
    for (int i = 0; i < z.r; ++i) {
      int u = q[i].user;
      int a = find(user.begin(), user.end(), u) - user.begin();
      if (a == z.n) {
        user.push_back(u);
        z.profile[z.n++] = (mix(u + 1931) % 13 + rotation) % 13;
      }
      z.owner[i] = a;
      z.a[i] = mix(seed + 1000 + q[i].id) % max(1, slots - 6);
      z.b[i] = min(slots - 1, z.a[i] + 6);
    }
    ++ticks;
    multi += z.n >= 2;
    maximum = max(maximum, z.n);
    shortage += credit < 16;
    if (static_masks) {
      assert(rule == MENU);
      for (int u = 0; u < z.n; u++)
        for (auto &p : pub[0][z.profile[u]])
          p = {(*static_masks)[z.profile[u]], 0, 0};
    }
    Batch b(z, static_masks ? 0 : 1);
    const int base = b.net.start.score;
    auto a = ask(b, trial, rule, credit, greedy);
    if (rule == MENU && !static_masks) {
      auto [g1, g2] = b.limit(trial, 8);
      possible += (g2 > 0);
      strict += (g1 == 0 && g2 > 0);
    }
    spent += a.charge;
    credit -= a.charge;
    assert(credit >= -1e-7);
    late += a.stale;
    rounds += !a.initial.empty();
    choices += a.chosen.size();
    waited += a.mode != "off" && a.mode != "direct" && a.mode != "stop";
    changed += any_of(a.chosen.begin(), a.chosen.end(), [&](Key k) {
      return none_of(a.initial.begin(), a.initial.end(), [&](Key l) { return same(k, l); });
    });
    Probe add[2];
    int count = 0;
    for (auto k : a.valid)
      add[count++] = b.replace(k, measured[trial][1][z.profile[k.id]][k.q].actual, 0);
    if (count == 2 && b.net.value(add[0], add[1]) > 0 && !b.net.value(add[0], emptyProbe) &&
        !b.net.value(add[1], emptyProbe)) {
      ++selected;
      if (b.limit(trial, 8).first == 0)
        ++hit;
    }
    Matching final = b.net.start;
    if (count) {
      for (int i = 0; i < count; ++i)
        b.net.flip(add[i]);
      // Recompute from scratch to respect priority even when a different assignment ties.
      fill_n(final.left, Max, -1);
      fill_n(final.right, Max, -1);
      final.free.reset();
      final.score = 0;
      for (int j = 0; j < slots; ++j)
        final.free.set(j);
      b.net.augment(final);
    }
    assert(final.score >= base);
    wins += final.score - base;
    if (log)
      *log << (variant.empty() ? name() : "fifo," + variant) << ',' << tick << ',' << q.size() << ','
           << z.n << ',' << base << ',' << a.mode << ',' << code(a.initial) << ',' << code(a.chosen)
           << ',' << a.charge << ',' << credit << ',';
    size_t hold = 0;
    int served = 0;
    for (int i = 0; i < (int)q.size(); ++i) {
      Job job = q[i];
      auto &u = users[job.user];
      int sl = i < z.r ? final.left[i] : -1;
      int chance = tick - job.time / period;
      assert(chance >= 1 && chance <= 3);
      if (sl >= 0) {
        bool ok = true;
        if (acceptance) {
          int profile = z.profile[z.owner[i]], box = 1 << z.slot[sl], option = 0;
          for (auto key : a.valid)
            if (key.id == z.owner[i] && (measured[trial][1][profile][key.q].actual & box))
              option = 1 + key.q;
          ok = (*acceptance)[trial][profile][option] & box;
        }
        if (log)
          *log << (served ? "|" : "") << job.id << '@' << (ok ? sl : -1 - sl);
        ++served;
        if (!ok) {
          ++failed;
          sl = -1;
        }
      }
      if (sl >= 0) {
        ++u.served;
        ++delivered;
        int time2 = 2 * (now - job.time + 8) + (1 << (z.slot[sl] % 6));
        assert(time2 < int(latency.size()));
        ++latency[time2];
      } else if (chance == 3)
        ++u.lost;
      else
        q[hold++] = job;
    }
    q.resize(hold);
    assert(served == final.score);
    if (log)
      *log << '\n';
  }
  double p95() {
    int sum = 0;
    for (int i = 0; i < int(latency.size()); i++) {
      sum += latency[i];
      if (20LL * sum >= 19LL * delivered)
        return i / 2.;
    }
    abort();
  }
};
int drive(sg::Engine &engine, istream &trace, vector<World> &worlds, int period, int slots,
          int rotation) {
  engine.load_platform("../experiments/platform.xml");
  int submitted = 0;
  sg::Actor::create("arrivals-and-dispatch", engine.host_by_name("cpu"), [&] {
    int next, u;
    bool ready = bool(trace >> next >> u);
    auto pending = [&]() {
      return any_of(worlds.begin(), worlds.end(), [](auto &w) { return !w.q.empty(); });
    };
    int tick = 1;
    while (ready || pending()) {
      if (ready && !pending())
        tick = next / period + 1;
      while (ready && next < tick * period) {
        sg::this_actor::sleep_until(next);
        Job job{submitted++, next, u};
        for (auto &w : worlds)
          w.arrive(job);
        ready = bool(trace >> next >> u);
      }
      sg::this_actor::sleep_until(tick * period);
      for (auto &w : worlds)
        w.dispatch(tick, period, slots, rotation);
      ++tick;
    }
  });
  engine.run();
  return submitted;
}
void read_tensor_tables() {
  ifstream table("scale/evidence/catalog.txt"), msgs("negotiate/evidence/messages.txt");
  assert(table && msgs);
  for (auto &m : pub)
    for (auto &row : m)
      for (auto &p : row) {
        int unused;
        double elapsed;
        table >> p.base >> p.pred >> p.forecast >> unused >> elapsed;
        assert(table);
      }
  int r, m, i, k;
  while (msgs >> r >> m >> i >> k) {
    auto &f = measured[r][m][i][k];
    msgs >> f.fresh >> f.cpu >> f.cpuMask >> f.cpuEst >> f.first >> f.sliceMask >> f.sliceEst >>
        f.tail >> f.actual;
    assert(msgs);
  }
}
#ifndef SZC_STREAM_LIBRARY
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  if (argc != 7 && argc != 8)
    return 2;
  bool additional = argc == 8;
  string dir = argv[1], source = argv[2];
  int period = stoi(argv[3]), slots = stoi(argv[4]), rotation = stoi(argv[5]);
  string prefix = argv[6];
  read_tensor_tables();
  ifstream trace(dir + "/" + source + ".txt");
  assert(trace);
  ofstream stats(prefix + ".csv"), accounts(prefix + ".users"), log;
  assert(stats && accounts);
  bool audit = !additional && source == "pai" && period == 60 && rotation == 0;
  if (audit) {
    log.open(prefix + ".log");
    log << setprecision(14)
        << "priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  vector<World> worlds;
  if (additional) {
    for (Rule a : {REPLAN, FIXED, QUOTA, OUTSIDE, FOUR})
      worlds.emplace_back(a, 0, 2., period);
    for (Rule a : {MENU, STOP, BACKUP, REPLAN})
      worlds.emplace_back(a, 2, 2., period);
  } else
    for (bool fair : {false, true})
      for (int a = 0; a < 7; ++a)
        for (double rate : {.5, 2., 8.}) {
          if (!a && rate != 2)
            continue;
          worlds.emplace_back(Rule(a), fair, rate, period);
          if (audit && rate == 2)
            worlds.back().log = &log;
        }
  int submitted = drive(engine, trace, worlds, period, slots, rotation);
  stats << setprecision(14);
  for (auto &w : worlds) {
    stringstream id;
    id << source << ',' << period << ',' << slots << ',' << rotation << ',' << w.name() << ','
       << w.rate;
    stats << id.str() << ',' << submitted << ',' << w.delivered << ',' << w.spent << ',' << w.p95()
          << ',' << w.ticks << ',' << w.multi << ',' << w.maximum << ',' << w.rounds << ','
          << w.choices << ',' << w.late << ',' << w.changed << ',' << w.waited << ',' << w.shortage
          << ',' << w.wins << ',' << w.selected << ',' << w.hit << ',' << w.possible << ','
          << w.strict << '\n';
    int total = 0;
    for (int j = 0; j < (int)w.users.size(); ++j) {
      auto &t = w.users[j];
      total += t.served + t.lost;
      accounts << id.str() << ',' << j << ',' << t.served << ',' << t.lost << '\n';
    }
    assert(total == submitted);
  }
}
#endif
