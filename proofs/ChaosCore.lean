/-
  Pure Chaos fragment. Every recursive call updates all three arguments at once.
  "none" returns the current arguments. "some" invokes the same function again.
  The resource budget is an observer, separate from the source language.
-/
namespace Chaos

structure State where
  pc : Nat
  a : Nat
  b : Nat
  deriving Repr, DecidableEq

inductive Expr where
  | lit (n : Nat)
  | pc | a | b
  | add (x y : Expr)
  | sub (x y : Expr)
  | mul (x y : Expr)
  | mod (x y : Expr)
  | div (x y : Expr)
  deriving Repr

inductive Term where
  | stop
  | branch (x y : Expr) (yes no : Term)
  | call (p x y : Expr)
  deriving Repr

def Expr.eval : Expr → State → Nat
  | .lit n, _   => n
  | .pc, s      => s.pc
  | .a, s       => s.a
  | .b, s       => s.b
  | .add x y, s => x.eval s + y.eval s
  | .sub x y, s => x.eval s - y.eval s
  | .mul x y, s => x.eval s * y.eval s
  | .mod x y, s => x.eval s % y.eval s
  | .div x y, s => x.eval s / y.eval s

def Term.eval : Term → State → Option State
  | .stop, _ => none
  | .branch x y yes no, s =>
    if x.eval s = y.eval s then yes.eval s else no.eval s
  | .call p x y, s => some ⟨p.eval s, x.eval s, y.eval s⟩

/-- Compile a finite dispatch table into nested equality tests. -/
def switch (test : Expr) : (n : Nat) → (Fin n → Term) → Term
  | 0, _       => .stop
  | n + 1, row => .branch test (.lit n) (row (Fin.last n))
                    (switch test n (fun i => row i.castSucc))

theorem switch_eval (test : Expr) (n : Nat) (row : Fin n → Term)
    (s : State) (i : Fin n) (hit : test.eval s = i.val) :
    (switch test n row).eval s = (row i).eval s := by
  induction n with
  | zero => exact Fin.elim0 i
  | succ n ih =>
    rw [switch, Term.eval, Expr.eval, hit]
    by_cases h : i.val = n
    · rw [if_pos h, show i = Fin.last n from Fin.ext h]
    · rw [if_neg h]
      exact ih (fun j => row j.castSucc) ⟨i.val, Nat.lt_of_le_of_ne
        (Nat.le_of_lt_succ i.isLt) h⟩ hit

structure Result (α : Type) where
  state : α
  halted : Bool
  steps : Nat
  deriving Repr, DecidableEq

variable {α β : Type}

def Result.map (r : Result α) (enc : α → β) : Result β :=
  ⟨enc r.state, r.halted, r.steps⟩

def Result.charge (r : Result α) : Result α := {r with steps := r.steps + 1}

/-- First inspect for halt, then charge one unit for a transition. -/
def run (step : α → Option α) (s : α) (fuel : Nat) : Result α :=
  match step s with
  | none   => ⟨s, true, 0⟩
  | some t =>
    match fuel with
    | 0     => ⟨s, false, 0⟩
    | f + 1 => (run step t f).charge

theorem simulation (src : α → Option α) (tgt : β → Option β) (enc : α → β)
    (one : ∀ s, tgt (enc s) = (src s).map enc) (s : α) (fuel : Nat) :
    run tgt (enc s) fuel = (run src s fuel).map enc := by
  induction fuel generalizing s with
  | zero =>
    rw [run, run, one]
    cases src s <;> rfl
  | succ n ih =>
    rw [run, run, one]
    cases src s with
    | none => rfl
    | some t =>
      change (run tgt (enc t) n).charge = (run src t n).charge.map enc
      rw [ih]
      rfl

inductive Halts (step : α → Option α) : α → α → Prop where
  | stop {s} (h : step s = none) : Halts step s s
  | more {s t y} (h : step s = some t) (tail : Halts step t y) : Halts step s y

/-- Finite semantics without a chosen resource bound. -/
theorem halts_iff_run (step : α → Option α) (s y : α) :
    Halts step s y ↔ ∃ fuel, (run step s fuel).halted = true ∧ (run step s fuel).state = y := by
  constructor
  · intro h
    induction h with
    | stop h =>
      refine ⟨0, ?_⟩
      rw [run, h]
      exact ⟨rfl, rfl⟩
    | more h _ ih =>
      obtain ⟨fuel, good⟩ := ih
      refine ⟨fuel + 1, ?_⟩
      rw [run, h]
      exact good
  · rintro ⟨fuel, good⟩
    induction fuel generalizing s with
    | zero =>
      rw [run] at good
      cases h : step s with
      | none =>
        rw [h] at good
        exact (show s = y from good.2) ▸ Halts.stop h
      | some t =>
        rw [h] at good
        exact Bool.noConfusion good.1
    | succ n ih =>
      rw [run] at good
      cases h : step s with
      | none =>
        rw [h] at good
        exact (show s = y from good.2) ▸ Halts.stop h
      | some t =>
        rw [h] at good
        exact Halts.more h (ih t good)

theorem halting_simulation (src : α → Option α) (tgt : β → Option β) (enc : α → β)
    (one : ∀ s, tgt (enc s) = (src s).map enc) (s : α) (o : β) :
    Halts tgt (enc s) o ↔ ∃ y, Halts src s y ∧ enc y = o := by
  refine (halts_iff_run ..).trans ?_
  constructor
  · rintro ⟨n, h⟩
    rw [simulation src tgt enc one] at h
    exact ⟨(run src s n).state, (halts_iff_run ..).mpr ⟨n, h.1, rfl⟩, h.2⟩
  · rintro ⟨y, hy, rfl⟩
    obtain ⟨n, halt, state⟩ := (halts_iff_run ..).mp hy
    refine ⟨n, ?_⟩
    rw [simulation src tgt enc one]
    exact ⟨halt, congrArg enc state⟩

theorem divergence_simulation (src : α → Option α) (tgt : β → Option β) (enc : α → β)
    (one : ∀ s, tgt (enc s) = (src s).map enc) (s : α) :
    (¬∃ o, Halts tgt (enc s) o) ↔ ¬∃ y, Halts src s y := by
  constructor
  · rintro h ⟨y, hy⟩
    exact h ⟨enc y, (halting_simulation src tgt enc one s _).mpr ⟨y, hy, rfl⟩⟩
  · rintro h ⟨o, ho⟩
    obtain ⟨y, hy, _⟩ := (halting_simulation src tgt enc one s o).mp ho
    exact h ⟨y, hy⟩

def resume (step : α → Option α) (r : Result α) (extra : Nat) : Result α :=
  if r.halted then r else
    let t := run step r.state extra
    {t with steps := r.steps + t.steps}

theorem resume_charge (step : α → Option α) (r : Result α) (extra : Nat) :
    resume step r.charge extra = (resume step r extra).charge := by
  obtain ⟨s, h, n⟩ := r
  cases h with
  | true => rfl
  | false =>
    change ({run step s extra with steps := n + 1 + (run step s extra).steps} : Result α) =
      {run step s extra with steps := n + (run step s extra).steps + 1}
    rw [Nat.succ_add]

/-- Segment boundaries are observationally irrelevant, including at halt. -/
theorem run_add (step : α → Option α) (s : α) (n m : Nat) :
    run step s (n + m) = resume step (run step s n) m := by
  induction n generalizing s with
  | zero =>
    rw [Nat.zero_add]
    conv => rhs; arg 2; rw [run]
    cases h : step s with
    | none => rw [run, h]; rfl
    | some t =>
      change run step s m = {run step s m with steps := 0 + (run step s m).steps}
      rw [Nat.zero_add]
  | succ n ih =>
    rw [Nat.succ_add, run, run]
    cases h : step s with
    | none => rfl
    | some t =>
      change (run step t (n+m)).charge = resume step (run step t n).charge m
      rw [ih, resume_charge]

theorem run_exhausted (step : α → Option α) (s : α) (n : Nat)
    (h : (run step s n).halted = false) :
    (run step s n).steps = n ∧ step (run step s n).state ≠ none := by
  induction n generalizing s with
  | zero =>
    rw [run] at h ⊢
    cases hs : step s with
    | none => rw [hs] at h; cases h
    | some t =>
      refine ⟨rfl, ?_⟩
      change step s ≠ none
      rw [hs]; exact Option.some_ne_none t
  | succ n ih =>
    rw [run] at h ⊢
    cases hs : step s with
    | none => rw [hs] at h; cases h
    | some t =>
      rw [hs] at h
      have p := ih t h
      exact ⟨congrArg Nat.succ p.1, p.2⟩

/-- The budgeted calling convention used in emitted Chaos source.
    The running total is passed *into* the next tail call. -/
inductive Observed (p : Term) (fuel : Nat) : State → Nat → Result State → Prop where
  | stop {s used} (h : p.eval s = none) :
      Observed p fuel s used ⟨s, true, used⟩
  | exhausted {s t} (h : p.eval s = some t) :
      Observed p fuel s fuel ⟨s, false, fuel⟩
  | call {s t used r} (h : p.eval s = some t) (more : used ≠ fuel)
      (tail : Observed p fuel t (used + 1) r) : Observed p fuel s used r

theorem Observed.unique {p : Term} {fuel used : Nat} {s : State} {x y : Result State}
    (hx : Observed p fuel s used x) (hy : Observed p fuel s used y) : x = y := by
  induction hx generalizing y with
  | stop h =>
    cases hy with
    | stop => rfl
    | exhausted h' | call h' => rw [h] at h'; cases h'
  | exhausted h =>
    cases hy with
    | stop h' => rw [h] at h'; cases h'
    | exhausted => rfl
    | call _ more => exact False.elim (more rfl)
  | call h more _ ih =>
    cases hy with
    | stop h' => rw [h] at h'; cases h'
    | exhausted => exact False.elim (more rfl)
    | call h' _ tail =>
      rw [h] at h'
      cases h'
      exact ih tail

def Result.offset {α : Type} (r : Result α) (used : Nat) : Result α :=
  {r with steps := used + r.steps}

theorem observed_run (p : Term) (s : State) (used extra : Nat) :
    Observed p (used + extra) s used ((run p.eval s extra).offset used) := by
  induction extra generalizing s used with
  | zero =>
    rw [run]
    cases h : p.eval s with
    | none => exact Observed.stop h
    | some t => exact Observed.exhausted h
  | succ n ih =>
    rw [run]
    cases h : p.eval s with
    | none => exact Observed.stop h
    | some t =>
      apply Observed.call h (Nat.ne_of_lt (Nat.lt_add_of_pos_right (Nat.zero_lt_succ _)))
      have tail := ih t (used + 1)
      unfold Result.offset at tail
      rw [Nat.succ_add, Nat.succ_add] at tail
      exact tail

/-- With the default accumulator the instrumented result is exactly run. -/
theorem observed_iff (p : Term) (s : State) (fuel : Nat) (r : Result State) :
    Observed p fuel s 0 r ↔ r = run p.eval s fuel := by
  have h := observed_run p s 0 fuel
  unfold Result.offset at h
  rw [Nat.zero_add, Nat.zero_add] at h
  constructor
  · exact fun obs => obs.unique h
  · intro eq; rw [eq]; exact h

namespace Counter

inductive Register where
  | a | b
  deriving Repr

inductive Instr (n : Nat) where
  | inc (reg : Register) (go : Fin n)
  | decjz (reg : Register) (zero positive : Fin n)
  | halt
  deriving Repr

abbrev Program (n : Nat) := Fin n → Instr n

structure Config (n : Nat) where
  pc : Fin n
  a : Nat
  b : Nat
  deriving Repr, DecidableEq

variable {n : Nat}

def encode (s : Config n) : State := ⟨s.pc.val, s.a, s.b⟩

/-- Source semantics. All successor labels are in bounds by construction. -/
def step (p : Program n) (s : Config n) : Option (Config n) :=
  match p s.pc with
  | .halt => none
  | .inc .a go => some ⟨go, s.a + 1, s.b⟩
  | .inc .b go => some ⟨go, s.a, s.b + 1⟩
  | .decjz .a z k =>
    match s.a with
    | 0 => some ⟨z, 0, s.b⟩
    | x + 1 => some ⟨k, x, s.b⟩
  | .decjz .b z k =>
    match s.b with
    | 0 => some ⟨z, s.a, 0⟩
    | y + 1 => some ⟨k, s.a, y⟩

def lower : Instr n → Term
  | .halt => .stop
  | .inc .a go => .call (.lit go.val) (.add .a (.lit 1)) .b
  | .inc .b go => .call (.lit go.val) .a (.add .b (.lit 1))
  | .decjz .a z k =>
    .branch .a (.lit 0) (.call (.lit z.val) .a .b)
      (.call (.lit k.val) (.sub .a (.lit 1)) .b)
  | .decjz .b z k =>
    .branch .b (.lit 0) (.call (.lit z.val) .a .b)
      (.call (.lit k.val) .a (.sub .b (.lit 1)))

def compile (p : Program n) : Term := switch .pc n (fun i => lower (p i))

theorem one_step (p : Program n) (s : Config n) :
    (compile p).eval (encode s) = (step p s).map encode := by
  unfold compile step
  rw [switch_eval .pc n _ (encode s) s.pc rfl]
  cases p s.pc with
  | halt => rfl
  | inc reg go => cases reg <;> rfl
  | decjz reg z k =>
    cases s with
    | mk pc x y => cases reg <;> cases x <;> cases y <;> rfl

theorem all_fuel (p : Program n) (s : Config n) (fuel : Nat) :
    run (compile p).eval (encode s) fuel = (run (step p) s fuel).map encode :=
  simulation _ _ _ (one_step p) s fuel

theorem halting (p : Program n) (s : Config n) (out : State) :
    Halts (compile p).eval (encode s) out ↔
      ∃ y, Halts (step p) s y ∧ encode y = out :=
  halting_simulation _ _ _ (one_step p) s out

theorem divergence (p : Program n) (s : Config n) :
    (¬∃ out, Halts (compile p).eval (encode s) out) ↔ ¬∃ y, Halts (step p) s y :=
  divergence_simulation _ _ _ (one_step p) s

theorem segmented (p : Program n) (s : Config n) (first extra : Nat) :
    resume (compile p).eval (run (compile p).eval (encode s) first) extra =
      (run (step p) s (first + extra)).map encode := by
  rw [← run_add, all_fuel]

end Counter

#print axioms Counter.one_step
#print axioms Counter.all_fuel
#print axioms Counter.halting
#print axioms Counter.divergence
#print axioms Counter.segmented
#print axioms run_exhausted
#print axioms observed_iff

end Chaos
