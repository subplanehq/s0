------------------------------ MODULE Migrate ------------------------------
(* Moving one key from an old S3 store to s0 while clients keep writing.
   Values are numbers, 0 means "no object". last is the newest confirmed value.
   phase: before (clients use the old store), draining (the old store refuses client writes),
   moving (clients use s0), back (rolled back), done (cut over).
   s0 holds a value and whether the key was ever touched there; a delete leaves a mark.
   The background copy reads the old store and writes to s0 later, in two steps.          *)
EXTENDS Naturals, Sequences
CONSTANTS MaxWrites, Bug
VARIABLES phase, oldv, newv, touched, copy, straggler, last, queue, n
vars == <<phase, oldv, newv, touched, copy, straggler, last, queue, n>>
Nothing == 99
Init == /\ phase = "before" /\ oldv = 1 /\ newv = 0 /\ touched = FALSE /\ copy = Nothing /\ straggler = Nothing
        /\ last = 1 /\ queue = <<>> /\ n = 1
WriteOld == /\ phase = "before" /\ n < MaxWrites /\ \E v \in {0, n + 1} : oldv' = v /\ last' = v
            /\ n' = n + 1 /\ UNCHANGED <<phase, newv, touched, copy, straggler, queue>>
\* A slow request on its way to the old store. It lands if the old store still takes client writes.
SendOld == /\ phase = "before" /\ straggler = Nothing /\ n < MaxWrites /\ straggler' = n + 1 /\ n' = n + 1
           /\ UNCHANGED <<phase, oldv, newv, touched, copy, last, queue>>
LandOld == /\ straggler # Nothing /\ straggler' = Nothing
           /\ IF phase = "before" \/ (Bug = "old_store_still_writable" /\ phase \in {"draining", "moving"})
              THEN oldv' = straggler /\ last' = straggler ELSE UNCHANGED <<oldv, last>>
           /\ UNCHANGED <<phase, newv, touched, copy, queue, n>>
Freeze == phase = "before" /\ phase' = "draining" /\ UNCHANGED <<oldv, newv, touched, copy, straggler, last, queue, n>>
Switch == phase = "draining" /\ phase' = "moving" /\ UNCHANGED <<oldv, newv, touched, copy, straggler, last, queue, n>>
WriteNew == /\ phase \in {"moving", "done"} /\ n < MaxWrites
            /\ \E v \in {0, n + 1} : /\ newv' = v /\ last' = v
                 /\ touched' = (IF Bug = "delete_leaves_no_mark" /\ v = 0 THEN FALSE ELSE TRUE)
                 /\ queue' = (IF phase = "moving" THEN Append(queue, v) ELSE queue)
            /\ n' = n + 1 /\ UNCHANGED <<phase, oldv, copy, straggler>>
\* The copy may start before the switch, to save time. What it copied then can be out of date.
CopyRead == /\ phase \in {"before", "draining", "moving"} /\ copy = Nothing /\ oldv # 0 /\ copy' = oldv
            /\ UNCHANGED <<phase, oldv, newv, touched, straggler, last, queue, n>>
CopyWrite == /\ copy # Nothing /\ phase \in {"before", "draining", "moving"} /\ copy' = Nothing
             /\ IF touched /\ Bug # "copy_overwrites" THEN UNCHANGED newv ELSE newv' = copy
             /\ UNCHANGED <<phase, oldv, touched, straggler, last, queue, n>>
\* What a client of s0 sees while moving: a touched key is s0's; anything else is asked of the old store.
Seen == IF touched THEN newv ELSE IF Bug = "trust_early_copy" /\ newv # 0 THEN newv ELSE oldv
\* Final pass: compares every untouched key with the old store before cutover, and removes what is gone there.
Finish == /\ phase = "moving" /\ copy = Nothing
          /\ newv' = (IF touched \/ Bug = "no_final_compare" THEN newv ELSE oldv) /\ touched' = TRUE /\ phase' = "done"
          /\ UNCHANGED <<oldv, copy, straggler, last, queue, n>>
\* s0 repeats its writes on the old store, in order, so that going back is possible.
Mirror == /\ queue # <<>> /\ phase \in {"moving"} /\ oldv' = Head(queue) /\ queue' = Tail(queue)
          /\ UNCHANGED <<phase, newv, touched, copy, straggler, last, n>>
RollBack == /\ phase = "moving" /\ (queue = <<>> \/ Bug = "roll_back_early") /\ phase' = "back"
            /\ UNCHANGED <<oldv, newv, touched, copy, straggler, last, queue, n>>
Next == WriteOld \/ SendOld \/ LandOld \/ Freeze \/ Switch \/ WriteNew \/ CopyRead \/ CopyWrite \/ Finish \/ Mirror \/ RollBack
Spec == Init /\ [][Next]_vars
ReadsRight == phase = "moving" => Seen = last
CutoverRight == phase = "done" => newv = last
RollbackRight == phase = "back" => oldv = last
Never_DeleteBeatsCopy == ~(phase = "done" /\ last = 0 /\ oldv # 0)
Never_LateRequestRefused == ~(phase = "moving" /\ straggler # Nothing)
=============================================================================
