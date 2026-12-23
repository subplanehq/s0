------------------------------- MODULE Voter --------------------------------
(* How does a voter know that its own log disk is old or lost its last write?
   Each voter keeps a small note on a SECOND disk of the same machine:
     [tm, vote, len, last] = term, vote, and the length and last term of the log
   it is about to confirm. The order is: sync the log, sync the note, answer.
   After a restart a voter whose log doesn't match its note is in doubt. It takes
   no part in elections until a leader has repaired it (see Answer). Doubt is
   itself written in the note, so another restart doesn't forget it.

   Three voters. At most one disk lies, and voters are alike, so it is voter 1's.
   Raft steps as in ../03-models/Raft.tla. done = what clients may have been told. *)
EXTENDS Naturals, Sequences, FiniteSets
CONSTANTS MaxTerm, MaxLog, MaxAppend, MaxLies, Lie, MaxDown, MaxCuts, Bug
VARIABLES tm, vote, log, note, role, votes, match, com, done, doubt, saved, lies, down, apps, cuts
vars == <<tm, vote, log, note, role, votes, match, com, done, doubt, saved, lies, down, apps, cuts>>
V == 1..3
Quorum(s) == Cardinality(s) >= 2
LastT(l) == IF l = <<>> THEN 0 ELSE l[Len(l)].tm
Min(a, b) == IF a < b THEN a ELSE b
Max(a, b) == IF a > b THEN a ELSE b
NoNote == [tm |-> 0, vote |-> 0, len |-> 0, last |-> 0]
Init ==
   /\ tm = [n \in V |-> 0] /\ vote = [n \in V |-> 0] /\ log = [n \in V |-> <<>>] /\ note = [n \in V |-> NoNote]
   /\ role = [n \in V |-> "f"] /\ votes = [n \in V |-> {}] /\ match = [n \in V |-> [k \in V |-> 0]]
   /\ com = [n \in V |-> 0] /\ done = <<>> /\ doubt = [n \in V |-> FALSE]
   /\ saved = [tm |-> 0, vote |-> 0, log |-> <<>>] /\ lies = 0 /\ down = {} /\ apps = 0 /\ cuts = 0
Up(n) == n \notin down
Sure(n) == ~doubt[n]
Notes(n) == n = 1 \/ MaxCuts > 0         \* only voters that can restart in this run need their note tracked
Zero == [k \in V |-> 0]                  \* a voter that stops leading forgets who had what
NoteLog(n, l) == [note[n] EXCEPT !.len = Len(l), !.last = LastT(l)]
Same(a, b) ==                           \* how many entries from the start two logs share
   Cardinality({i \in 1..Min(Len(a), Len(b)) : \A j \in 1..i : a[j] = b[j]})
Covers(n) == note[n].len = Len(log[n]) /\ note[n].last = LastT(log[n])

(* ---- elections. Term and vote are synced on both disks before the answer leaves ---- *)
Voted(n, t, c) == IF Bug = "note_without_vote" \/ ~Notes(n) THEN note ELSE [note EXCEPT ![n].tm = t, ![n].vote = c]
Timeout(n) ==
   /\ Up(n) /\ Sure(n) /\ role[n] # "l" /\ tm[n] < MaxTerm
   /\ tm' = [tm EXCEPT ![n] = @ + 1] /\ vote' = [vote EXCEPT ![n] = n] /\ note' = Voted(n, tm[n] + 1, n)
   /\ role' = [role EXCEPT ![n] = "c"] /\ votes' = [votes EXCEPT ![n] = {n}]
   /\ UNCHANGED <<log, match, com, done, doubt, saved, lies, down, apps, cuts>>
Grant(n, c) ==
   /\ n # c /\ Up(n) /\ Up(c) /\ Sure(n) /\ role[c] = "c"
   /\ tm[c] > tm[n] \/ (tm[c] = tm[n] /\ vote[n] = 0)
   /\ LastT(log[c]) > LastT(log[n]) \/ (LastT(log[c]) = LastT(log[n]) /\ Len(log[c]) >= Len(log[n]))
   /\ tm' = [tm EXCEPT ![n] = tm[c]] /\ vote' = [vote EXCEPT ![n] = c] /\ note' = Voted(n, tm[c], c)
   /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![c] = @ \cup {n}, ![n] = {}] /\ match' = [match EXCEPT ![n] = Zero]
   /\ UNCHANGED <<log, com, done, doubt, saved, lies, down, apps, cuts>>
Win(n) ==
   /\ Up(n) /\ role[n] = "c" /\ Quorum(votes[n]) /\ Len(log[n]) < MaxLog
   /\ role' = [role EXCEPT ![n] = "l"] /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], v |-> 0])]
   /\ match' = [match EXCEPT ![n] = [k \in V |-> 0]]
   /\ UNCHANGED <<tm, vote, note, votes, com, done, doubt, saved, lies, down, apps, cuts>>

(* ---- the log ---- *)
Write(n) ==
   /\ Up(n) /\ role[n] = "l" /\ Len(log[n]) < MaxLog /\ apps < MaxAppend /\ apps' = apps + 1
   /\ log' = [log EXCEPT ![n] = Append(@, [tm |-> tm[n], v |-> apps + 1])]
   /\ UNCHANGED <<tm, vote, note, role, votes, match, com, done, doubt, saved, lies, down, cuts>>
Early(n) == Bug = "note_beside_log"     \* the note is written at the same time, so it can land first
NoteFirst(l, n) ==                      \* only with that bug: power fails after the note, before the log
   /\ Early(n) /\ Up(l) /\ role[l] = "l" /\ (IF n = l THEN TRUE ELSE Up(n) /\ tm[l] >= tm[n])
   /\ note' = [note EXCEPT ![n] = [NoteLog(n, log[l]) EXCEPT !.tm = tm[l]]]
   /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, doubt, saved, lies, down, apps, cuts>>
Copy(l, n) ==                           \* n syncs a prefix of the leader's log. It has not answered yet
   /\ l # n /\ Up(l) /\ Up(n) /\ role[l] = "l" /\ tm[l] >= tm[n]
   /\ \E k \in 1..Len(log[l]) :
        LET new == SubSeq(log[l], 1, k)
            keep == Len(log[n]) >= k /\ SubSeq(log[n], 1, k) = new
            grows == Len(log[n]) <= k /\ SubSeq(new, 1, Len(log[n])) = log[n]
            cut == ~keep /\ ~grows IN
        /\ ~keep
        (* entries are thrown away: the note must stop claiming them BEFORE the log changes *)
        /\ cut /\ Bug # "note_lowered_late" => note[n].len <= Same(log[l], log[n]) \/ doubt[n]
        /\ log' = [log EXCEPT ![n] = new]
        /\ com' = [com EXCEPT ![n] = Max(Min(com[l], k), IF @ > k THEN k ELSE @)]
   /\ tm' = [tm EXCEPT ![n] = tm[l]] /\ vote' = [vote EXCEPT ![n] = IF tm[n] = tm[l] THEN @ ELSE 0]
   /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}] /\ match' = [match EXCEPT ![n] = Zero]
   /\ UNCHANGED <<note, done, doubt, saved, lies, down, apps, cuts>>
Lower(l, n) ==                          \* a leader's log disagrees with n's, so the entries above that point are not confirmed
   LET k == Same(log[l], log[n])
       to == IF Bug = "note_lowered_to_zero" THEN 0 ELSE k IN      \* what both share may be confirmed: the note must keep claiming it
   /\ l # n /\ Up(l) /\ Up(n) /\ role[l] = "l" /\ tm[l] >= tm[n] /\ Sure(n)
   /\ k < Min(Len(log[l]), Len(log[n])) /\ note[n].len > k
   /\ note' = [note EXCEPT ![n].len = to, ![n].last = LastT(SubSeq(log[n], 1, to))]
   /\ UNCHANGED <<tm, vote, log, role, votes, match, com, done, doubt, saved, lies, down, apps, cuts>>
Prefix(a, b) == Len(a) <= Len(b) /\ SubSeq(b, 1, Len(a)) = a
Answer(l, n) ==                         \* n syncs the note, then tells the leader (the leader counts itself this way too)
   /\ Up(l) /\ Up(n) /\ role[l] = "l" /\ tm[l] = tm[n] /\ log[n] # <<>> /\ Prefix(log[n], log[l])
   /\ match[l][n] < Len(log[n]) \/ doubt[n]
   (* Doubt ends once n holds an entry of this leader's own term AND everything it had confirmed to this same leader.
      Until then the note stays as it is. An older leader's entries need no check: whoever was elected since has them. *)
   /\ LET own == LastT(log[n]) = tm[l]
          back == note[n].last = tm[l] => Len(log[n]) >= note[n].len
          clear == own /\ (back \/ Bug = "doubt_ends_early") IN
      /\ doubt' = [doubt EXCEPT ![n] = @ /\ ~clear]
      /\ note' = IF Bug = "no_note" \/ ~Notes(n) \/ (doubt[n] /\ ~clear) THEN note
                 ELSE [note EXCEPT ![n] = [NoteLog(n, log[n]) EXCEPT !.tm = tm[n], !.vote = vote[n]]]
   /\ match' = [match EXCEPT ![l][n] = Max(@, Len(log[n]))]
   /\ UNCHANGED <<tm, vote, log, role, votes, com, done, saved, lies, down, apps, cuts>>
Advance(l) ==
   /\ Up(l) /\ role[l] = "l"
   /\ \E k \in (com[l] + 1)..Len(log[l]) :
        /\ log[l][k].tm = tm[l] /\ Quorum({n \in V : match[l][n] >= k})
        /\ com' = [com EXCEPT ![l] = k]
        /\ done' = IF k > Len(done) THEN SubSeq(log[l], 1, k) ELSE done
   /\ UNCHANGED <<tm, vote, log, note, role, votes, match, doubt, saved, lies, down, apps, cuts>>

(* ---- restart: believe the higher term, then compare the log with the note ---- *)
Reads(n, t, v, l) ==
   LET useNote == note[n].tm > t \/ (note[n].tm = t /\ v = 0) IN
   [tm |-> IF useNote THEN note[n].tm ELSE t, vote |-> IF useNote THEN note[n].vote ELSE v,
    (* a log LONGER than the note is a crash between the two syncs, never answered for, and fine *)
    doubt |-> IF Bug = "note_compares_length" THEN Len(l) < note[n].len
              ELSE Len(l) < note[n].len \/ (note[n].len > 0 /\ l[note[n].len].tm # note[n].last)]
Restart(n, t, v, l) ==
   LET r == Reads(n, t, v, l) IN
   /\ log' = [log EXCEPT ![n] = l] /\ tm' = [tm EXCEPT ![n] = r.tm] /\ vote' = [vote EXCEPT ![n] = r.vote]
   /\ doubt' = [doubt EXCEPT ![n] = @ \/ r.doubt]
   /\ role' = [role EXCEPT ![n] = "f"] /\ votes' = [votes EXCEPT ![n] = {}] /\ com' = [com EXCEPT ![n] = 0] /\ match' = [match EXCEPT ![n] = Zero]
LoseLastWrite ==                        \* the log disk said "synced" and dropped the last entry
   /\ Lie = "lost_write" /\ lies < MaxLies /\ lies' = lies + 1 /\ log[1] # <<>>
   /\ Restart(1, tm[1], vote[1], SubSeq(log[1], 1, Len(log[1]) - 1))
   /\ UNCHANGED <<note, done, saved, down, apps, cuts>>
Copied == /\ Lie = "old_disk" /\ MaxLies > 0 /\ lies = 0 /\ saved.tm = 0 /\ tm[1] > 0 /\ saved' = [tm |-> tm[1], vote |-> vote[1], log |-> log[1]]
          /\ UNCHANGED <<tm, vote, log, note, role, votes, match, com, done, doubt, lies, down, apps, cuts>>
OldDisk ==                              \* last week's log disk is put back. The second disk is the current one
   /\ Bug # "both_disks_old" /\ lies < MaxLies /\ lies' = lies + 1 /\ saved.tm > 0 /\ (saved.tm # tm[1] \/ saved.log # log[1])
   /\ Restart(1, saved.tm, saved.vote, saved.log)
   /\ UNCHANGED <<note, done, saved, down, apps, cuts>>
BothOld ==                              \* the whole machine is restored from a backup. Not covered by the design
   /\ Bug = "both_disks_old" /\ lies < MaxLies /\ lies' = lies + 1 /\ saved.tm > 0 /\ (saved.tm # tm[1] \/ saved.log # log[1])
   /\ log' = [log EXCEPT ![1] = saved.log] /\ tm' = [tm EXCEPT ![1] = saved.tm] /\ vote' = [vote EXCEPT ![1] = saved.vote]
   /\ note' = [note EXCEPT ![1] = [tm |-> saved.tm, vote |-> saved.vote, len |-> Len(saved.log), last |-> LastT(saved.log)]]
   /\ role' = [role EXCEPT ![1] = "f"] /\ votes' = [votes EXCEPT ![1] = {}] /\ com' = [com EXCEPT ![1] = 0] /\ match' = [match EXCEPT ![1] = Zero]
   /\ UNCHANGED <<done, doubt, saved, down, apps, cuts>>
PowerCut ==                             \* everything restarts from what is synced
   /\ cuts < MaxCuts /\ cuts' = cuts + 1
   /\ LET r(n) == Reads(n, tm[n], vote[n], log[n]) IN
      /\ tm' = [n \in V |-> r(n).tm] /\ vote' = [n \in V |-> r(n).vote] /\ doubt' = [n \in V |-> doubt[n] \/ r(n).doubt]
   /\ role' = [n \in V |-> "f"] /\ votes' = [n \in V |-> {}] /\ com' = [n \in V |-> 0] /\ match' = [n \in V |-> Zero]
   /\ UNCHANGED <<log, note, done, saved, lies, down, apps>>
Die(n) == /\ Cardinality(down) < MaxDown /\ n \notin down /\ down' = down \cup {n}
          /\ UNCHANGED <<tm, vote, log, note, role, votes, match, com, done, doubt, saved, lies, apps, cuts>>
Return(n) == /\ n \in down /\ down' = down \ {n}
             /\ UNCHANGED <<tm, vote, log, note, role, votes, match, com, done, doubt, saved, lies, apps, cuts>>
Next == \/ LoseLastWrite \/ Copied \/ OldDisk \/ BothOld \/ PowerCut
        \/ \E n \in V : \/ Timeout(n) \/ Win(n) \/ Write(n) \/ Advance(n) \/ Die(n) \/ Return(n)
                        \/ \E k \in V : Grant(n, k) \/ Copy(n, k) \/ Lower(n, k) \/ Answer(n, k) \/ NoteFirst(n, k)
Spec == Init /\ [][Next]_vars

(* ---- promises ---- *)
Agreed(n) == role[n] = "l" /\ com[n] > 0 /\ log[n][com[n]].tm = tm[n]
NoLostEntry == \A n \in V : Agreed(n) => \/ Prefix(SubSeq(log[n], 1, com[n]), done) \/ Prefix(done, SubSeq(log[n], 1, com[n]))
Kept == \A n \in V : (Agreed(n) /\ \A k \in V : tm[k] <= tm[n]) => Prefix(done, log[n])
OneLeader == \A a, b \in V : role[a] = "l" /\ role[b] = "l" /\ tm[a] = tm[b] => a = b
(* Without a lying disk a restart never puts anyone in doubt, so a power cut can't leave a cluster unable to elect *)
NoFalseDoubt == lies = 0 => \A n \in V : ~doubt[n]
Never_DoubtCleared == ~(lies > 0 /\ ~doubt[1] /\ Len(done) >= 2 /\ \E n \in V : role[n] = "l" /\ match[n][1] >= 2 /\ note[1].len < Len(done) + 1)
Never_Doubt == ~doubt[1]
=============================================================================
