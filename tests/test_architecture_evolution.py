"""Follow one cohort from a generalist to a reusable learned team operator."""

from copy import deepcopy
import json
import unittest

from chaos import Evaluator, Framework, LanguageError, Settings, compile_executable
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from examples.feedback.architecture_study import EXAMS, TRAIN, measure
from tests.test_architecture import IMPORT, job, samples


DEMO = example_path("architecture").read_text(encoding="utf-8")


class AdaptiveTeam(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.step = ProgramBundle(
            IMPORT
            + """
            fn check(n) { input.tests }
            await A.step(input.state,input.job,check)
        """
        )
        cls.describe = ProgramBundle(IMPORT + "A.describe(input)")
        cls.feedback = ProgramBundle(IMPORT + "A.assess(input.state,input.sample)")
        cls.route = ProgramBundle(
            IMPORT + "await A.run(input.state,input.name,input.x)"
        )
        cls.states = [Evaluator().run(IMPORT + "A.create(2)")]
        for name in "abcd":

            def fn(x, y):
                return measure(name, (x, y))

            r = cls.teach(cls.states[-1], fn, name)
            if not r["accepted"]:
                raise AssertionError(r)
            cls.states.append(r["state"])
        cls.candidate = cls.teach(cls.states[4], mix, "e")
        cls.cold = cls.candidate["state"]
        cls.hot = cls.cold
        for x in (4, 5, 6):
            cls.hot = cls.score(cls.hot, x, True)

    @classmethod
    def teach(cls, state, fn, name):
        data = dict(
            state=state,
            job=job(fn, name, TRAIN),
            tests=samples(fn, EXAMS.get(name, [(4, 5), (-3, -5)])),
        )
        return Evaluator().run(cls.step, {"input": data})

    @classmethod
    def score(cls, state, x, good):
        sample = dict(name="e", born=5, x=[x, 7], y=mix(x, 7) + int(not good))
        return Evaluator().run(
            cls.feedback, {"input": dict(state=state, sample=sample)}
        )["state"]

    def graph(self, s):
        return Evaluator().run(self.describe, {"input": s})

    def test_change_of_binding_not_task_renaming_creates_a_specialist(self):
        alias = self.teach(self.states[1], lambda x, y: x * x, "copy")
        self.assertTrue(alias["accepted"])
        info = self.graph(alias["state"])
        self.assertEqual(info["operators"][0]["tasks"], ["a", "copy"])
        self.assertEqual(info["specialists"], [])
        self.assertEqual(self.graph(self.states[2])["specialists"], ["op1"])

    def test_weighted_joint_is_reusable_and_reversible(self):
        self.assertEqual(self.candidate["operation"], "collaborate")
        self.assertEqual(self.candidate["parents"], ["a", "d"])
        self.assertEqual(self.cold["bank"]["nodes"][-1]["weights"], [2, -3])
        self.assertEqual(self.graph(self.cold)["teams"], {})
        self.assertEqual(self.graph(self.hot)["teams"]["team5"]["axes"], [0, 1])
        data = {"input": self.hot}
        self.assertEqual(
            Evaluator().run(IMPORT + 'A.operator(input,"team5")([-2,5])', data), -7
        )
        bad = self.score(self.score(self.hot, 7, False), 8, False)
        self.assertEqual(self.graph(bad)["teams"], {})
        for s, trace in [(self.hot, ["e"]), (bad, ["a", "d", "e"])]:
            result = Evaluator().run(
                self.route, {"input": dict(state=s, name="e", x=[-2, 5])}
            )
            self.assertEqual((result["value"], result["trace"]), (-7, trace))

    def test_validated_cooperation_changes_next_structure_not_just_labels(self):
        def square(x, y):
            return mix(x, y) ** 2

        control = self.teach(self.cold, square, "new")
        self.assertFalse(control["accepted"])
        hot = self.teach(self.hot, square, "new")
        self.assertEqual(
            (hot["operation"], hot["accepted"], hot["parents"]), ("extend", True, ["e"])
        )
        state = json.loads(json.dumps(hot["state"]))
        point = [-3, 4]
        r = Evaluator().run(
            self.route, {"input": dict(state=state, name="new", x=point)}
        )
        self.assertEqual(r["value"], square(*point))
        self.assertEqual(r["waves"], [["e"], ["new"]])
        self.assertEqual(r["actors"][0], "team5")
        self.assertEqual(self.graph(state)["turn"], 6)

    def test_strategy_preview_matches_execution_and_respects_host_capacity(self):
        revised = deepcopy(self.cold)
        revised["policy"]["history"][-1] = dict(
            mode="inherit", budget=2, tried=2, outcome="exhausted"
        )
        r = self.teach(revised, lambda a, b: 1 + a + b + a * a * b * b, "unknown")
        self.assertEqual((r["reason"], r["candidates"]), ("budget", 12))
        self.assertEqual(self.graph(revised)["plan"], r["plan"])
        self.assertEqual(r["state"]["policy"]["history"][-1]["budget"], 4)

    def test_prior_growth_functions_and_unlabelled_proposals_keep_separate_clocks(self):
        state = Evaluator().run(
            IMPORT + "A.adopt(input)", {"input": self.states[1]["bank"]}
        )
        self.assertEqual((state["origin"], state["policy"]["turn"]), (1, 0))
        r = self.teach(state, lambda x, y: x * x + y, "load")
        self.assertEqual((r["operation"], r["parents"]), ("compose", ["a"]))
        a = Evaluator().run(
            IMPORT
            + """
            fn check(q) { [{x:[3,4],y:625}] }
            await A.explore(input,[[1,2],[2,0],[1,1]],check)
        """,
            {"input": self.states[2]},
        )
        self.assertTrue(a["accepted"])
        self.assertEqual((a["state"]["origin"], self.graph(a["state"])["turn"]), (1, 3))
        self.assertEqual(a["state"]["policy"], self.states[2]["policy"])
        broken = dict(a["state"], origin=0)
        with self.assertRaises(LanguageError) as error:
            self.graph(broken)
        self.assertNotIsInstance(error.exception, ResourceLimit)

    def test_unordered_channels_bypass_task_text_and_select_nearest(self):
        rows = [
            dict(x=list(p), signals=dict(renamed=3 * p[0], other=p[0])) for p in TRAIN
        ]
        r = Evaluator().run(
            IMPORT
            + """
            fn check(q) { [{x:[3,4],y:3}] }
            await A.learn(A.create(2),input,check)
        """,
            {"input": rows},
        )
        self.assertEqual((r["name"], r["accepted"]), ("other", True))

    def test_editor_and_executable_paths(self):
        self.assertFalse(analyze(DEMO)["diagnostics"])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(":memory:")) as app:
            app.create_project("demo", source=DEMO, capabilities=[])
            for mode in (None, "reject"):
                compiled = app.start_executable("demo", 1, image, mode).result(45)
                if mode is None:
                    self.assertEqual(
                        (compiled["operation"], compiled["result"]), ("rebind", 9)
                    )
                else:
                    self.assertEqual(compiled["reason"], "holdout")
                for backend in ("source", "graph"):
                    self.assertEqual(
                        app.start("demo", 1, mode, mode=backend).result(45), compiled
                    )


def mix(x, y):
    return 2 * x**2 - 3 * max(0, y)
