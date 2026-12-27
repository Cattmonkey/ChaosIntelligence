import ChaosCore
import ChaosTape
import Lean.Data.Json
import Lean.Util.CollectAxioms
import Lean.Elab.Command

-- Fail closed on every transitive axiom dependency, even if a future
-- compiler changes the wording of the human-readable #print messages.
run_cmd do
  let claims := [
    ``Chaos.Counter.one_step, ``Chaos.Counter.all_fuel, ``Chaos.Counter.halting,
    ``Chaos.Counter.divergence, ``Chaos.Counter.segmented, ``Chaos.run_exhausted, ``Chaos.observed_iff,
    ``Chaos.Tape.read_pack, ``Chaos.Tape.step_correct, ``Chaos.Tape.run_correct,
    ``Chaos.Tape.halts_iff, ``Chaos.Tape.diverges_iff, ``Chaos.Tape.segmented,
    ``Chaos.Tape.universal, ``Chaos.Tape.input_output]
  for decl in claims do
    let deps ← Lean.collectAxioms decl
    unless deps.isEmpty do throwError m!"{decl} depends on {deps}"

/-!
  Independent executable boundary. Feed the *same* compiled tree to a
  source printer and its original machine to the Lean evaluator.
  The host tests parse and execute the printed programs in Chaos.
-/
namespace Chaos
open Lean (Json toJson)

/-- Saturation and zero divisors follow Nat, including for hand-written terms.
    The two compilers only subtract in positive branches and divide by bases ≥ 2. -/
def Expr.render : Expr → String
  | .lit n   => toString n
  | .pc      => "pc"
  | .a       => "a"
  | .b       => "b"
  | .add x y => "(" ++ x.render ++ " + " ++ y.render ++ ")"
  | .sub x y => "max([0, " ++ x.render ++ " - " ++ y.render ++ "])"
  | .mul x y => "(" ++ x.render ++ " * " ++ y.render ++ ")"
  | .mod x y =>
    let m := "(" ++ x.render ++ " % " ++ y.render ++ ")"
    match y with
    | .lit (_ + 1) => m
    | _ => "(if " ++ y.render ++ " == 0 { " ++ x.render ++ " } else { " ++ m ++ " })"
  | .div x y =>
    let d := "floordiv(" ++ x.render ++ ", " ++ y.render ++ ")"
    match y with
    | .lit (_ + 1) => d
    | _ => "(if " ++ y.render ++ " == 0 { 0 } else { " ++ d ++ " })"

private def done (status : String) : String :=
  "{status: \"" ++ status ++ "\", pc: pc, a: a, b: b, steps: used}"

def Term.body : Term → String → String
  | .stop, pad => pad ++ done "halted"
  | .branch x y yes no, pad =>
    pad ++ "if " ++ x.render ++ " == " ++ y.render ++ " {\n" ++
      yes.body (pad ++ "  ") ++ "\n" ++ pad ++ "} else {\n" ++
      no.body (pad ++ "  ") ++ "\n" ++ pad ++ "}"
  | .call p x y, pad =>
    pad ++ "if used == fuel {\n" ++ pad ++ "  " ++ done "fuel_exhausted" ++ "\n" ++
      pad ++ "} else {\n" ++ pad ++ "  compiled(" ++ p.render ++ ", " ++
      x.render ++ ", " ++ y.render ++ ", fuel, used + 1)\n" ++ pad ++ "}"

def Term.render (t : Term) : String :=
  "fn compiled(pc:Int, a:Int, b:Int, fuel:Int, used:Int=0) -> Record {\n" ++
    t.body "  " ++ "\n}"

/-- The same body with the signature supported by std/bootstrap.
    One program consumes every input, always starting at zero cost. -/
def Term.coreSource (t : Term) : String :=
  "fn compiled(pc, a, b, fuel, used) {\n" ++ t.body "  " ++
    "\n}\ncompiled(input.pc, input.a, input.b, input.fuel, 0)\n"

def stateFields (s : State) : List (String × Json) :=
  [("pc", toJson s.pc), ("a", toJson s.a), ("b", toJson s.b)]

def vector {α : Type} (src : α → Option α) (encode : α → State) (s : α) (fuel : Nat) : Json :=
  let r := run src s fuel
  let status := if r.halted then "halted" else "fuel_exhausted"
  Json.mkObj [
    ("input", Json.mkObj (("fuel", toJson fuel) :: stateFields (encode s))),
    ("expected", Json.mkObj ([("steps", toJson r.steps), ("status", toJson status)] ++
       stateFields (encode r.state)))]

def program {α : Type} (term : Term) (step : α → Option α) (encode : α → State)
    (cases : List (α × Nat)) (extra : List (String × Json) := []) : Json :=
  Json.mkObj (extra ++ [
    ("source", toJson term.render),
    ("coreSource", toJson term.coreSource),
    ("cases", toJson (cases.map (fun (s, f) => vector step encode s f)))])

namespace Counter

def Register.name : Register → String
  | .a => "a"
  | .b => "b"

def instruction {n : Nat} : Instr n → Json
  | .halt => Json.mkObj [("op", "halt")]
  | .inc r go => Json.mkObj [("op", "inc"), ("register", toJson r.name), ("next", toJson go.val)]
  | .decjz r z k => Json.mkObj [("op", "decjz"), ("register", toJson r.name),
                                ("zero", toJson z.val), ("nonzero", toJson k.val)]

def suite {n : Nat} (p : Program n) (cases : List (Config n × Nat)) : Json :=
  program (compile p) (step p) encode cases
    [("table", toJson (Array.ofFn (fun i => instruction (p i))))]

def transfer : Program 3 := fun i =>
  if i == 0 then .decjz .a 2 1 else if i == 1 then .inc .b 0 else .halt

def reverseTransfer : Program 3 := fun i =>
  if i == 2 then .decjz .b 1 0 else if i == 0 then .inc .a 2 else .halt

def loop : Program 1 := fun _ => .inc .a 0

end Counter

def binaryIncrement : Json :=
  let t : Tape.Config 3 1 := ⟨0, [], [2, 2, 2]⟩
  let cases : List (Tape.Config 3 1 × Nat) :=
    ((List.range 10).map fun f => (t, f)) ++
    [(⟨0, [], []⟩, 2), (⟨0, [], [2, 1]⟩, 4), (⟨0, [], List.replicate 48 2⟩, 98)]
  program (Tape.compile Tape.increment) (Tape.step Tape.increment) Tape.encode cases

def suites : Json :=
  Json.mkObj [
    ("transfer", Counter.suite Counter.transfer
      [(⟨2, 4, 8⟩, 0), (⟨0, 0, 3⟩, 0), (⟨0, 0, 3⟩, 1), (⟨1, 1, 4⟩, 1),
       (⟨0, 4, 5⟩, 8), (⟨0, 4, 5⟩, 9), (⟨0, 37, 5⟩, 80)]),
    ("reverse", Counter.suite Counter.reverseTransfer
      [(⟨2, 3, 0⟩, 1), (⟨2, 3, 2⟩, 4), (⟨2, 3, 2⟩, 5), (⟨2, 2^80, 3⟩, 7)]),
    ("loop", Counter.suite Counter.loop
      [(⟨0, 0, 0⟩, 0), (⟨0, 1, 2⟩, 64)]),
    ("increment", binaryIncrement)]

end Chaos

def main (args : List String) : IO Unit :=
  match args with
  | [] => IO.println (Chaos.suites.pretty 110)
  | ["increment"] => do
    IO.println (Chaos.Tape.compile Chaos.Tape.increment).render
    IO.println "compiled(0, 0, 26, 8)"
  | ["transfer"] => do
    IO.println (Chaos.Counter.compile Chaos.Counter.transfer).render
    IO.println "compiled(0, 37, 5, 75)"
  | _ => throw (IO.userError "usage: lean --run Examples.lean [increment|transfer]")
