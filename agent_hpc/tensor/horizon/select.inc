  int chances = 3, access = 0;
  bool fallback=false;
  int triggers=0, activated=0;
  bool sequential = false;
  vector<int> finished;
  int availableRounds=0, pairRounds=0, largest=0, rawPairs=0, visiblePairs=0;
  int strictRounds=0, gap=0, atTwo=0, atMany=0, fifoGap=0, hashGap=0;
  int wideJoint=0, wideStep=0;
  Bundle accessible(Batch &b, int tick, int mode) {
    Bundle opts;
    for (auto &p : b.pool) opts.push_back(p);
    if (!mode || opts.size()<=2) return opts;
    if (mode==1) { opts.resize(2); return opts; }
    auto rank=[&](Key k){return mix(U(tick)*1000003+uid[k.id]+97231);};
    Bundle sorted=opts;
    sort(sorted.begin(),sorted.end(),[&](Key x,Key y){return rank(x)<rank(y);});
    opts.erase(remove_if(opts.begin(),opts.end(),[&](Key x){return rank(x)>rank(sorted[1]);}),opts.end());
    assert(opts.size()==2);
    return opts;
  }
  Bundle selectOffers(Batch &b,int tick) {
    int n=b.pool.size();
    ++availableRounds;
    pairRounds+=n>=2;
    largest=max(largest,n);
    rawPairs+=n*(n-1)/2;
    auto opts=accessible(b,tick,access);
    int k=opts.size();
    visiblePairs+=k*(k-1)/2;
    auto solve=[&](bool step,const Bundle &menu){return b.solve(step,8.,{},{},&menu);};
    if (fallback) {
      auto first=solve(true,opts);
      if (!first.keys.empty() || n<2 || (sequential && n>2)) return first.keys;
      ++triggers;
      auto both=solve(false,opts);
      activated+=!both.keys.empty();
      return both.keys;
    }
    auto choice=solve(sequential,opts);
    if (!sequential && n>=2) {
      auto other=solve(true,opts);
      int delta=choice.predicted-other.predicted;
      assert(delta>=0);
      strictRounds+=delta>0 && other.predicted==0;
      gap+=delta;
      if (n==2) atTwo+=delta;
      else atMany+=delta;
      if (!access && n>2) {
        for (int mode:{1,2}) {
          auto small=accessible(b,tick,mode);
          int j=solve(false,small).predicted, s=solve(true,small).predicted;
          assert(j>=s && choice.predicted>=j);
          if (mode==1) {
            fifoGap+=j-s;
            wideJoint+=choice.predicted-j;
            wideStep+=other.predicted-s;
          } else hashGap+=j-s;
        }
      }
    }
    return choice.keys;
  }
