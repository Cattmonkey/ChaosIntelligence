[简体中文](README.md) · **English**

# Chaos Intelligence

<p align="center">
  <a href="https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip"><strong>Download project ZIP</strong></a> ·
  <a href="#film">Watch the film</a> · <a href="https://chaosl.starsatai.com/">Interactive demo</a> ·
  <a href="#start-in-your-own-directory">Quick start</a> ·
  <a href="docs/MODEL_EXAMPLES.md">Agent examples</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="https://github.com/Cattmonkey/ChaosIntelligence/issues">Feedback</a>
</p>

**Chaos is a functional programming language with first-class agents.** Pass an agent to a function or give an agent a function as a tool, all in one `.chaos` program.

Take an order that exceeds its budget. Let code calculate the total in cents and ask a model to explain the overrun. **If the model skips the calculation, the program can reject its answer** by checking the tool call record. [Budget example](examples/learning-models/function-tools.chaos) · [Agent values](docs/AGENT_VALUES.md) · [Function tools](docs/FUNCTION_TOOLS.md)

<a id="film"></a>

## Off by One · How do you test a function that a program rewrites?

[![Off by One. Edit Chaos code, inspect the test results and trace the run in the IDE.](showcase/preview.gif)](https://chaosl.starsatai.com/#film)

[Watch the 60-second recording](https://chaosl.starsatai.com/#film) · [Run the example](examples/showcase/one-off/README.md) · [Download 1080p](https://chaosl.starsatai.com/film.mp4) · [Chinese captions](showcase/film.zh.vtt) · [Production notes](showcase/README.md)

For input `14`, the first candidate returns `42`. The test expects `43`. A local agent passes three observations to a neural network. The program first uses the learned weight alone, then includes the learned bias. **All three tests fail on the first attempt and pass on the second.** The IDE shows the calls behind the result.

Change `await report(20)` to `await report(30)` in [main.chaos](examples/showcase/one-off/main.chaos). Save and rerun. The candidate’s output changes from `61` to `91`. The original function on disk still returns its input. The example runs offline without an API key.

## Combine an agent and a function in four lines

What is 6 × 7? The local `review` agent checks for a submission. The `accept` function checks the number. Use `compose` to turn both into a reusable grader.

```chaos
agent review { provider: "local", mode: "review", tools: [] }
fn accept(r) { r.review.nonEmpty && r.result == 6 * 7 }
let check = compose(accept, review);
map(check, ["", 41, 42])
```

The blank, incorrect and correct answers yield **`[false, false, true]`**. [Get the example](https://chaosl.starsatai.com/#compose) and run `./chaos run check.chaos` in the extracted [project ZIP](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip). On Windows use `.\chaos.cmd run check.chaos`. This example runs offline with Python 3.9+ and no model key.

## What can I build?

| Goal | Starting point |
| --- | --- |
| Review one proposal from three angles | Use `async` and `gather` for [concurrent analysis](examples/learning-models/parallel.chaos) of usability, engineering and maintenance. Pass results to a [reviewer](examples/learning-models/pipeline.chaos). |
| Give a Bot a long-running goal | [Plan, act and verify](examples/learning-models/goal-bot.chaos) in bounded rounds. [Persist progress](examples/durable-bot/main.chaos), [send guidance at checkpoints and follow events](docs/REALTIME.md). |
| Turn experience into reusable code | [Test proposed functions](docs/FEEDBACK.md) before [adopting a new version](docs/SELF_PROGRAMMING.md). Bots can [propose learning goals](docs/GROWTH.md) and track how often new functions help later tasks. |
| Check multiple devices | Authorize actions on [computers](docs/COMPUTERS.md), [phones](docs/MOBILE_COMPUTERS.md) or [robots](docs/ROBOT_DEVICES.md), then verify the evidence for each action. |
| Publish interactive results | Run the same source in the [CLI](docs/COMMAND_LINE.md), [web IDE](docs/IDE.md) or [SDK](docs/SDK.md). Return [interactive reports](docs/GENERATIVE_UI.md) and inspect calls in the IDE. |
| Reproduce experiments | Simulate [quantum measurements](https://chaosl.starsatai.com/#quantum) and [fading memory](https://chaosl.starsatai.com/#bio) in software. Train neural networks with [PyTorch and GPU support](docs/GPU_COMPUTE.md) or replay [recorded Apple GPU runs](https://chaosl.starsatai.com/#lab). |

### Who checks an agent’s answer?

[Watch “Who Verifies?”](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Intelligence-Verify.mp4) · [Inspect the test results](https://chaosl.starsatai.com/#experiment)

The [quickstart program](examples/learning-core/main.chaos) creates an offline report of the two attempts. The [film example](examples/showcase/one-off/README.md) also reruns the first candidate, applies the accepted one to a fresh input and shows a runtime graph in the IDE.

Download the [project ZIP](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip), extract it and run `./chaos quickstart --open` in the folder containing `main.chaos`. On Windows use `.\chaos.cmd quickstart --open`. This creates an editable experiment and offline report in a new `chaos-lab` folder. Requires Python 3.9+. No model key needed.

**Inside the IDE.** This 15-second recording shows a different program returning an interactive dashboard, sorting the results, then tracing the calls behind it.

[![Run a program and inspect the result in the Chaos IDE](showcase/ide.gif)](https://chaosl.starsatai.com/#report)

[Try three interactive experiments](https://chaosl.starsatai.com/#compute). Estimate an unknown angle from simulated quantum measurements, explore fading memory with synthetic signals, or review five neural training rounds recorded on a Mac GPU. The first two are software simulations.

## One terminal, two independent checks

Run `./bin/chaos run examples/noca-fleet.chaos` from source version 0.158.0 or later. Without input it returns `"Task"` offline. With [dedicated NOCA Lite targets](docs/COMPUTERS.md#从一个终端调度多台虚拟机), [one program](examples/noca-fleet.chaos) can check a web page and run a named terminal recipe in parallel. Each result has its own evidence and acceptance decision. The [visual reader](examples/noca-reader.chaos) shows how a model can decide when to scroll and stop. Bindings default to observation only. Live VMs require separate setup and validation.

## A small language example

Functions are values. Agents use the same call syntax.

```chaos
fn twice(f: Function, x) { f(f(x)) }
fn add_one(x: Int) -> Int { x + 1 }

twice(add_one, 40)
```

This returns `42`, without a model, an API key, or a network connection.

```chaos
agent teacher {
  provider: "model",
  role: "planner",
  prompt: "Explain the programming concept with one short example.",
  tools: [],
  maxSteps: 3
}

teacher("What is a closure?")
```

Configure a provider with `./chaos configure --models` or the project's `/control` page. The agent inherits the configured role; credentials stay out of source code. Declaring an agent does not call a model—the final expression does. Model requests may incur provider charges.

[Multi-role pipeline](examples/learning-models/pipeline.chaos) · [Concurrent analysis](examples/learning-models/parallel.chaos) · [Function tools](examples/learning-models/function-tools.chaos) · [Goal Bot](examples/learning-models/goal-bot.chaos)

[Reproduce the IDE demo](examples/showcase/README.md) · [Report program](examples/showcase/live-report.chaos) · [Runtime networks](docs/LIVE_NETWORK_UI.md)

## Start in your own directory

Download [**Chaos-Project.zip**](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest/download/Chaos-Project.zip), extract it into a new directory, and open a terminal next to `main.chaos`. The [release page](https://github.com/Cattmonkey/ChaosIntelligence/releases/latest) also provides the SDK and source archives.

**Requires Python 3.9+.** The current runtime uses Python; everyday programming uses Chaos commands. The package does not bundle Python or every optional dependency.

```sh
# Run the included program: 42
./chaos run

# Prepare the project environment, then open the IDE
./chaos setup --yes
./chaos
```

On Windows PowerShell, use `.\chaos.cmd` in place of `./chaos`. Setup installs project dependencies, runs self-checks, and saves configuration; it needs access to a Python package source. Open the actual address printed by the launcher.

Prefer the terminal? Use `./chaos -c '40 + 2'` or `./chaos repl --empty`. An installed CLI uses `chaos`; the source checkout uses `./bin/chaos`. Explicit Python entry points remain available when needed.

[Installation](docs/INSTALLATION.md) · [Getting started](docs/GETTING_STARTED.md) · [Command line](docs/COMMAND_LINE.md)

### How do I update?

In project ZIPs from v0.159.0, `./chaos update --check` checks GitHub for a stable release. Stop your project and use `./chaos update` to install it, or `./chaos rollback` to switch back. For older ZIPs, first use `./chaos replace "/path/to/Chaos-Project.zip"`. Retained launchers may require `./chaos replace --latest` on subsequent upgrades. See the [update guide](docs/UPDATES.md).

## Compose more than a chat

**Can a program improve its own macros?** Run `./bin/chaos run examples/learning-language/main.chaos`. Tests reject a proposal that reads the input twice. The next macro reads it once and turns 14 into 42. The active version still returns 14 until the reviewed change is adopted and run again. [See the example](examples/learning-language/main.chaos) · [Read the protocol](docs/FEEDBACK.md)

| Capability | Explore |
| --- | --- |
| Functions, closures, modules, macros, generators, and async tasks | [Language reference](docs/LANGUAGE.md) · [Language contract](docs/LANGUAGE_CONTRACT.md) |
| Rebuild the first-order compiler and interpreter with `./bin/chaos bootstrap` and compare three generated sources byte for byte | [Compiler](chaos/stdlib/bootstrap.chaos) · [Guide](docs/SELF_PROGRAMMING.md) |
| Learn a policy from observations, emit an ordinary Chaos function and verify it against held-out cases | [Run the offline example](examples/learning-core/main.chaos) |
| Machine-checked simulation of arbitrary single-tape machines by the unbounded pure core | [Lean proofs and reproducible vectors](proofs/README.md) · [Binary increment](examples/bootstrap.chaos) |
| Train dense networks in pure Chaos. With PyTorch, combine convolution, attention and Transformer encoder blocks, train on batches and save the updated weights. | [Online learning](examples/learning-neural.chaos) · [Batch training](examples/torch-neural.chaos) · [Learn a sensor trend](examples/torch-layers.chaos) · [Accept updates after validation](examples/torch-controller.chaos) · [Setup](docs/GPU_COMPUTE.md) |
| Run `./bin/chaos run --example circuit` to see asynchronous planning, local limits, Q-learning and calibration on a simulated actuator. | [Source](examples/circuit.chaos) · [Protocol and experiments (中文)](docs/CIRCUITS.md) |
| Compare rehearsal with continued training on the newest task using `./bin/chaos run --example retention`. Review old and new skills before adopting a candidate. | [Experiment](examples/feedback/retention.chaos) · [Policy review](examples/feedback/consolidate.chaos) · [Results and methods (中文)](docs/CONTINUAL_LEARNING.md) |
| Learn the effect of an action and compare short plans. Run `./bin/chaos run --example world` to see a controller withhold its next proposal after a prediction error. | [Example](examples/feedback/world.chaos) · [Ten simulated changes in actuator response](docs/WORLD_MODELS.md) |
| Can a controller distinguish slowing down from reversing? Run `./bin/chaos run --example adapt`. Use `--example transfer` to compare shared neural weights on independent tasks before adopting them. | [Recovery](examples/feedback/adapt.chaos) · [Transfer](examples/feedback/transfer.chaos) · [Experiments](docs/ADAPTATION.md) |
| Can a program learn reusable functions? Run `./bin/chaos run --example library --db ./sensors.sqlite3` with a fresh database. Repeat with `--input-json -3` to inspect the generated source and result 8. | [Function induction](docs/INDUCTION.md) · [Example](examples/feedback/library.chaos) |
| Which reading would distinguish competing programs? Try `./bin/chaos run --example discover`. Run `--example abstract` to extract one common operation from three calibration tasks and replay 15 checks. | [Active measurement and reuse](docs/DISCOVERY.md) · [Example](examples/feedback/abstract.chaos) |
| Can a program learn from readings alone? Run `./bin/chaos run --example synthesize` to combine two learned functions and check a third on unseen inputs. | [Program synthesis](docs/SYNTHESIS.md) · [Example](examples/feedback/synthesize.chaos) |
| When should a program stop reusing old functions? Run `./bin/chaos run --example strategy` to see a rejected prediction change the next search. | [Four rounds and benchmarks](docs/STRATEGY.md) · [Example](examples/feedback/strategy.chaos) |
| Can a Bot learn when to measure again? Run `./bin/chaos run --example cognition` to learn a decision tree from previous tasks. Try `--input-json '"shift"'` to see a failure caught by independent checks. | [Meta-learning and evaluation](docs/COGNITION.md) · [Example](examples/feedback/cognition.chaos) |
| Can a Bot learn a new sensor readout without overwriting earlier ones? Run `./bin/chaos run --example plasticity` and compare with `--input-json '"compose"'` for a task requiring no gradient updates. | [Neural module growth and reuse](docs/PLASTICITY.md) · [Example](examples/feedback/plasticity.chaos) |
| Can three modules serve four tasks? Run `./bin/chaos run --example compact` to reclaim a slot, or add `--input-json '"reject"'` to see a misleading proposal rejected. | [Module consolidation and independent review](docs/CONSOLIDATION.md) · [Example](examples/feedback/consolidate_modules.chaos) |
| Can a Bot choose its next lesson? Run `./bin/chaos run --example curriculum`. Add `--input-json '"all"'` to see how an apparently easy signal fails an independent test. | [Adaptive curriculum](docs/CURRICULUM.md) · [Example](examples/feedback/curriculum.chaos) |
| Can a Bot reuse sums and differences to learn a product? Run `./bin/chaos run --example structure` or add `--input-json '"reject"'` to veto the candidate with a held-out example. | [Structure search and transfer](docs/STRUCTURE.md) · [Example](examples/feedback/structure.chaos) |
| Which two switches interact? Start with an empty bank using `./bin/chaos run --example invent`. The Bot chooses probes, fits a network and checks unseen inputs. | [Active discovery](docs/INVENTION.md) · [Example](examples/feedback/invent.chaos) |
| Can a Bot propose a third function after learning two? Try `./bin/chaos run --example growth`. The Bot combines learned functions, tests one proposal on independent inputs and tracks use over time. | [Capability growth](docs/GROWTH.md) · [Example](examples/feedback/growth.chaos) |
| Can agents turn repeated collaboration into a new operator? Run `./bin/chaos run --example architecture` to transfer a learned operator. The persistent example shows how feedback combines specialists and restores separate calls after drift. | [Evolving architectures](docs/ARCHITECTURE.md) · [Example](examples/feedback/architecture.chaos) |
| Local Aer measurements and read-only numerical signals | [Hybrid readout](examples/feedback/hybrid.chaos) · [Experiments](examples/feedback/README.md) |
| Goals, persistent work, and user guidance at receiving checkpoints | [Native Bots](docs/NATIVE_BOTS.md) · [Real-time interaction](docs/REALTIME.md) |
| Model configuration and reusable agent workflows | [Model setup](docs/MODEL_CONFIGURATION.md) · [Five model examples](docs/MODEL_EXAMPLES.md) |
| Tools, computers, mobile devices, robots, and HID adapters | [Function tools](docs/FUNCTION_TOOLS.md) · [Devices](docs/ROBOT_DEVICES.md) |
| Supported numerical workloads on CPU, CUDA, or Apple M-series MPS | [GPU computing](docs/GPU_COMPUTE.md) · [Metal](docs/GPU_METAL.md) |
| Integration with existing applications | [Python SDK](docs/SDK.md) · [HTTP API](docs/HTTP_API.md) |

Device and GPU features depend on the relevant hardware, dependencies, configuration, and permissions. Current physical-machine acceptance is based on macOS with Python 3.9/3.13; platform launchers do not imply that every feature has been tested on every operating system.

Chaos has its own language semantics and documented computational core. Complete Python/Lisp compatibility, general-purpose machine-code AOT, and an independent garbage collector are not claimed. See the [language contract](docs/LANGUAGE_CONTRACT.md) for supported behavior and boundaries.

## Earlier films

[The Eleventh Reading](https://github.com/Cattmonkey/ChaosIntelligence/blob/6beda87b7a3bff9489c5ceeb03dccd0a98eadea9/showcase/film.mp4) · [Replay the collaboration experiment](https://chaosl.starsatai.com/#architecture) · [Can One Agent Take Over?](https://github.com/Cattmonkey/ChaosIntelligence/blob/afedcfb35ad4679b53a327db445c5489d37181ad/showcase/film.mp4) · [Who Verifies?](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.159.0/Chaos-Intelligence-Verify.mp4)

<a id="research-film"></a>

### 3 minutes 34 seconds: Beyond the Curves

<img src="docs/assets/research-film/poster.jpg" alt="Beyond the Curves: five scientists and three engineers, all fictional agents" width="100%">

**A research team, expressed as a callable program.**

Five scientists and three engineers—all agents. A convincing fit leads them through independent validation, sensitivity to initial conditions, and a new experiment with a simplified neural excitability model. Hypotheses become function calls; evidence shapes the next question.

https://github.com/user-attachments/assets/b3def22d-53de-4867-9644-0367949d7a06

[Download the 1080p film](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/Chaos-Intelligence-Beyond-the-Curves-1080p.mp4) · [Reproduce the research](examples/research-lab/README.md) · [Cast, data, and production notes](docs/assets/research-film/README.md)

The fictional agents are dramatized; scientific figures come from actual numerical experiments. Chaos executes integration and error calculations, while NumPy/SciPy provide regression and independent references. [Experiments and model-call acceptance](docs/assets/research-film/README.md). Mandarin narration and captions.

<details>
<summary>Watch the existing 2-minute-35-second product introduction</summary>

The language, the IDE, and the systems you can compose with them. **Mandarin narration and captions.**

https://github.com/user-attachments/assets/2aa53c85-8d36-4e21-8322-2bdc9188f17a

[Download the 1080p film](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/Chaos-Intelligence-Brand-Film-1080p.mp4) · [Chinese subtitles](https://github.com/Cattmonkey/ChaosIntelligence/releases/download/v0.154.4/captions.zh-CN.srt)

The film combines actual product screens with labeled capability illustrations. Business figures in the reports are demonstration inputs.

</details>

## Learn, build, and contribute

Most tutorials, reference pages, and walkthrough captions are currently **in Chinese**. This English introduction covers the starting path; the linked source examples are the next step.

- **Try a workflow:** run an [example](examples/showcase/README.md) and share what helped or got in your way.
- **Build an integration:** start with the [SDK](docs/SDK.md) and [developer guide](docs/DEVELOPER.md).
- **Improve the project:** report reproducible issues, contribute fixes, or help make the documentation accessible to more developers.
- **Keep your own work:** use the documented [replace and rollback workflow](docs/UPDATES.md) when upgrading an existing project.

[Browse documentation](docs/README.md) · [Open an issue](https://github.com/Cattmonkey/ChaosIntelligence/issues) · [Support the project](README.md#支持项目)

## License

Original material is **source-available** under the [Chaos No-AI-Training License 1.0](LICENSE). It permits ordinary use, modification, redistribution, and commercial use subject to its terms, while restricting use of covered material for AI/model training without separate permission. This is **not an OSI-approved open-source license**.

Normal inference and coding assistance are permitted under the license's conditions. Third-party components retain their own licenses; see [third-party notices](THIRD_PARTY_NOTICES.md). The repository license does not override separate platform agreements. [License guide](docs/LICENSING.md)
