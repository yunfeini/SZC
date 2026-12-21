#define SZC_STREAM_LIBRARY
#include <stream/sim.cpp>
int main(int argc,char **argv) {
  sg::Engine engine(&argc,argv);
  assert(argc==7 || argc==8);
  bool gates=argc==8;
  string src=argv[1],prefix=argv[2];
  int period=stoi(argv[3]),rotation=stoi(argv[4]),gpu=stoi(argv[5]),split=stoi(argv[6]);
  ifstream in("drift/evidence/tables.txt"),trace("stream/evidence/"+src+".txt");
  for(auto &p:plans) in>>p.base>>p.initial>>p.extra>>p.forecast;
  for(auto &g:sampled) for(auto &c:g) for(auto &ph:c) for(auto &f:ph) for(auto &v:f)
    in>>v.duration>>v.mask;
  assert(in && trace);
  vector<World> worlds;
  ofstream out(prefix+".csv"),changes(prefix+".jobs"),detail;
  bool audit=!gates && src=="pai" && !rotation && !gpu && !split;
  if(audit) {
    detail.open(prefix+".log");
    detail<<setprecision(14)<<"priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  const string menus[]={"all","fifo","hash"};
  for(auto arm:{REAL,ALWAYS}) for(int chances:{1,3}) for(int access:{0,1,2}) for(bool step:{false,true}) {
    if(gates && access) continue;
    worlds.emplace_back(STOP,0,2.,period);
    auto &w=worlds.back();
    w.fallback=gates; w.card=gpu;w.split=split;w.condition=1;w.cap=2;w.arm=arm;
    w.chances=chances;w.access=access;w.sequential=step;
    w.variant=names[arm]+"/"+to_string(chances)+"/"+menus[access]+"/"+(step?"step":"joint");
    if(audit)w.log=&detail;
  }
  int submitted=drive(engine,trace,worlds,period,5,rotation);
  out<<setprecision(14);
  for(size_t i=0;i<worlds.size();i++){
    auto &w=worlds[i];
    stringstream key;
    key<<src<<','<<period<<','<<rotation<<','<<gpu<<','<<split<<','<<names[w.arm]<<','<<w.chances<<','<<menus[w.access];
    int total=0,failed=0,done=0,tests=0,exhausted=0,exposed=0,certified=0;
    double paid=0;
    for(int u=0;u<int(w.users.size());u++){
      auto &a=w.users[u];
      total+=a.served+a.lost;
      done+=a.served;
      if(u>=int(w.state.size()))continue;
      auto &s=w.state[u];
      assert(w.role(u)!=LIMITED || s.failures<=2);
      assert((w.role(u)!=VERIFIED && w.arm!=ALWAYS) || s.exposed==s.certified);
      exhausted+=w.role(u)==LIMITED && s.failures==2;
      failed+=s.failures;tests+=s.tests;paid+=s.paid;exposed+=s.exposed;certified+=s.certified;
    }
    assert(total==submitted && done==w.delivered && failed==w.failed && tests==w.verifiedActions && abs(paid-w.spent)<1e-5);
    assert(w.finished.size()==size_t(submitted) && count(w.finished.begin(),w.finished.end(),0)==submitted-done);
    if(gates){
      out<<key.str()<<','<<(w.sequential?"two":"gate")<<','<<submitted<<','<<done<<','<<w.spent
         <<','<<failed<<','<<exhausted<<','<<w.pairRounds<<','<<w.triggers<<','<<w.activated<<'\n';
      continue;
    }
    if(!w.sequential){
      auto &other=worlds[i+1];
      for(int j=0;j<submitted;j++)
        if(w.finished[j]!=other.finished[j])
          changes<<key.str()<<','<<j<<','<<w.finished[j]<<','<<other.finished[j]<<'\n';
    }
    out<<key.str()<<','<<(w.sequential?"step":"joint")<<','<<submitted<<','<<done<<','<<w.p95()<<','<<w.spent
       <<','<<w.ticks<<','<<w.rounds<<','<<tests<<','<<w.unverifiedActions<<','<<w.late<<','<<exposed<<','<<certified
       <<','<<failed<<','<<exhausted<<','<<w.selected<<','<<w.competitive<<','<<w.availableRounds<<','<<w.pairRounds
       <<','<<w.largest<<','<<w.rawPairs<<','<<w.visiblePairs<<','<<w.strictRounds<<','<<w.gap<<','<<w.atTwo<<','<<w.atMany
       <<','<<w.fifoGap<<','<<w.hashGap<<','<<w.wideJoint<<','<<w.wideStep<<'\n';
  }
  assert(out && changes);
}
