import ChaosCore

/-!
A direct compiler from deterministic, single-tape Turing machines to the
pure Chaos fragment. Neither machine runs the other's interpreter. The
source stores symbols in lists, and the target uses only three naturals.
-/
namespace Chaos.Tape

/-- A finite alphabet of size k + 2, with symbol 0 reserved for blank. -/
abbrev Symbol (k : Nat) := Fin (k + 2)

inductive Move where
  | left | right | stay
  deriving Repr, DecidableEq

structure Action (n k : Nat) where
  next : Fin n
  write : Symbol k
  move : Move
  deriving Repr, DecidableEq

/-- Each entry either specifies a transition or halts without a write. -/
abbrev Machine (n k : Nat) := Fin n → Symbol k → Option (Action n k)

/-- The nearest cell comes first. The right list starts *at* the head.
    Both lists extend with infinitely many implicit blanks. -/
structure Config (n k : Nat) where
  pc : Fin n
  left : List (Symbol k)
  right : List (Symbol k)
  deriving Repr, DecidableEq

variable {n k : Nat}

def blank : Symbol k := ⟨0, Nat.zero_lt_succ _⟩

def advance (s : Config n k) (a : Action n k) : Config n k :=
  match a.move with
  | .left  => ⟨a.next, s.left.tail, s.left.headD blank :: a.write :: s.right.tail⟩
  | .right => ⟨a.next, a.write :: s.left, s.right.tail⟩
  | .stay  => ⟨a.next, s.left, a.write :: s.right.tail⟩

def step (m : Machine n k) (s : Config n k) : Option (Config n k) :=
  (m s.pc (s.right.headD blank)).map (advance s)

/-- Little-endian, base k + 2. In particular an empty wing costs no storage. -/
def pack : List (Symbol k) → Nat
  | [] => 0
  | x :: xs => x.val + (k + 2) * pack xs

def encode (s : Config n k) : State := ⟨s.pc.val, pack s.left, pack s.right⟩

-- Derive the two stack laws together by induction. The small cancellation
-- proof keeps these theorems independent of propositional extensionality.
private theorem cancel (x b : Nat) : x + b - b = x := by
  induction b with
  | zero => rfl
  | succ b ih => rw [Nat.add_succ, Nat.succ_sub_succ_eq_sub, ih]

private theorem unpack {x b : Nat} (h : x < b) (a : Nat) :
    (x + b * a) % b = x ∧ (x + b * a) / b = a := by
  induction a with
  | zero => exact ⟨Nat.mod_eq_of_lt h, Nat.div_eq_of_lt h⟩
  | succ a ih =>
    rw [Nat.mul_succ, ← Nat.add_assoc]
    have big := Nat.le_add_left b (x + b * a)
    rw [Nat.mod_eq_sub_mod big, Nat.div_eq_sub_div (Nat.zero_lt_of_lt h) big,
        cancel, ih.1, ih.2]
    exact ⟨rfl, rfl⟩

theorem head_pack (xs : List (Symbol k)) :
    pack xs % (k + 2) = (xs.headD blank).val := by
  cases xs with
  | nil => rfl
  | cons x xs => exact (unpack x.isLt (pack xs)).1

theorem tail_pack (xs : List (Symbol k)) :
    pack xs / (k + 2) = pack xs.tail := by
  cases xs with
  | nil => exact Nat.zero_div _
  | cons x xs => exact (unpack x.isLt (pack xs)).2

/-- The output can be read at any offset. Omitting trailing blanks loses
    no observable information, even when the machine moves into fresh tape. -/
def digit (base : Nat) (v : Nat) : Nat → Nat
  | 0 => v % base
  | i + 1 => digit base (v / base) i

theorem read_pack (xs : List (Symbol k)) (i : Nat) :
    digit (k + 2) (pack xs) i = (xs.getD i blank).val := by
  induction i generalizing xs with
  | zero =>
    rw [digit, head_pack]
    cases xs <;> rfl
  | succ i ih =>
    rw [digit, tail_pack, ih]
    cases xs <;> rfl

/-- Emit a single simultaneous tail call, or a return. The divisor in
    all emitted expressions is a positive literal, never a tape value. -/
def emit : Option (Action n k) → Term
  | none => .stop
  | some a =>
    let base := Expr.lit (k + 2)
    let pushed := Expr.add (.lit a.write.val) (.mul base (.div .b base))
    match a.move with
    | .left  => .call (.lit a.next.val) (.div .a base)
                   (.add (.mod .a base) (.mul base pushed))
    | .right => .call (.lit a.next.val) (.add (.lit a.write.val) (.mul base .a))
                   (.div .b base)
    | .stay  => .call (.lit a.next.val) .a pushed

/-- Both finite tables are eliminated at compile time. -/
def compile (m : Machine n k) : Term :=
  switch .pc n fun q =>
    switch (.mod .b (.lit (k + 2))) (k + 2) fun x => emit (m q x)

theorem emit_eval (s : Config n k) (a : Option (Action n k)) :
    (emit a).eval (encode s) = (a.map (advance s)).map encode := by
  cases a with
  | none => rfl
  | some a =>
    obtain ⟨q, w, dir⟩ := a
    cases dir <;> dsimp only [emit, Term.eval, Expr.eval, advance, Option.map,
      encode, pack]
    · rw [tail_pack, head_pack, tail_pack]
    · rw [tail_pack]
    · rw [tail_pack]

theorem step_correct (m : Machine n k) (s : Config n k) :
    (compile m).eval (encode s) = (step m s).map encode := by
  unfold compile step
  rw [switch_eval .pc n _ (encode s) s.pc rfl,
      switch_eval (.mod .b (.lit (k + 2))) (k + 2) _ (encode s)
        (s.right.headD blank) (head_pack s.right)]
  exact emit_eval _ _

theorem run_correct (m : Machine n k) (s : Config n k) (fuel : Nat) :
    run (compile m).eval (encode s) fuel = (run (step m) s fuel).map encode :=
  simulation _ _ _ (step_correct m) s fuel

theorem halts_iff (m : Machine n k) (s : Config n k) (out : State) :
    Halts (compile m).eval (encode s) out ↔
      ∃ t, Halts (step m) s t ∧ encode t = out :=
  halting_simulation _ _ _ (step_correct m) s out

theorem diverges_iff (m : Machine n k) (s : Config n k) :
    (¬∃ out, Halts (compile m).eval (encode s) out) ↔ ¬∃ t, Halts (step m) s t :=
  divergence_simulation _ _ _ (step_correct m) s

theorem segmented (m : Machine n k) (s : Config n k) (first extra : Nat) :
    resume (compile m).eval (run (compile m).eval (encode s) first) extra =
      (run (step m) s (first + extra)).map encode := by
  rw [← run_add, run_correct]

/-- One finite function per machine, independent of input and fuel. -/
theorem universal (m : Machine n k) :
    ∃ program : Term, ∀ (s : Config n k) (out : State),
      Halts program.eval (encode s) out ↔ ∃ t, Halts (step m) s t ∧ encode t = out :=
  ⟨compile m, halts_iff m⟩

/-- Every finite input, every stop state, and all output cells on both
    sides of the head. This uses pointwise observations so trailing blanks
    on a finite tape representation do not introduce spurious outputs. -/
theorem input_output (m : Machine n k) :
    ∃ program : Term, ∀ (start : Fin n) (input : List (Symbol k))
        (stop : Fin n) (left right : Nat → Nat),
      (∃ out, Halts program.eval ⟨start.val, 0, pack input⟩ out ∧
          out.pc = stop.val ∧ ∀ i, digit (k + 2) out.a i = left i ∧
                                    digit (k + 2) out.b i = right i) ↔
      (∃ t, Halts (step m) ⟨start, [], input⟩ t ∧
          t.pc = stop ∧ ∀ i, (t.left.getD i blank).val = left i ∧
                              (t.right.getD i blank).val = right i) := by
  refine ⟨compile m, ?_⟩
  intro start input stop left right
  let s : Config n k := ⟨start, [], input⟩
  constructor
  · rintro ⟨out, h, p, cells⟩
    obtain ⟨t, ht, rfl⟩ := (halts_iff m s out).mp h
    refine ⟨t, ht, Fin.ext p, ?_⟩
    intro i
    rw [← read_pack, ← read_pack]
    exact cells i
  · rintro ⟨t, h, p, cells⟩
    refine ⟨encode t, (halts_iff m s _).mpr ⟨t, h, rfl⟩, congrArg Fin.val p, ?_⟩
    intro i
    dsimp only [encode]
    rw [read_pack, read_pack]
    exact cells i

/-- Binary increment. The tape alphabet is blank, zero, one.
    Scan right, carry left, then stop on the updated digit. -/
def increment : Machine 3 1 := fun q x =>
  if q == 0 then
    if x == 0 then some ⟨1, 0, .left⟩ else some ⟨0, x, .right⟩
  else if q == 1 then
    if x == 2 then some ⟨1, 1, .left⟩ else some ⟨2, 2, .stay⟩
  else none

-- Binary 111 becomes 1000. Both values use ternary packing, nearest first.
example : run (compile increment).eval ⟨0, 0, 26⟩ 8 = ⟨⟨2, 0, 41⟩, true, 8⟩ := by
  decide

#print axioms read_pack
#print axioms step_correct
#print axioms run_correct
#print axioms halts_iff
#print axioms diverges_iff
#print axioms segmented
#print axioms universal
#print axioms input_output

end Chaos.Tape
