# Intelligent Dispatch Decision Simulator

A truck is about to leave the fulfilment centre and a few orders are still missing a product. Leave now and those customers get an incomplete order. Wait and more orders are complete, but the truck may reach the hub late, the vans leave late, and customers who had nothing missing get their groceries late.

This project answers one question: **how many minutes, from 0 to 15, should this truck wait?** It plays every option against the same 1,000 simulated futures, follows the effect all the way to each customer's door, and recommends the wait that completes the most orders while staying inside the delay risk you accept.

**[Try the live demo](https://kaankuzu1.github.io/dispatch-decision-simulator/)**. It runs the real engine in your browser, with nothing to install.

![Decision Simulator: orders completed, risk and extra delay for every wait from 0 to 15 minutes](docs/decision-simulator.jpg)

## What inspired this

It is 17:00. A truck full of groceries is ready to leave, but one product in one customer's order has not arrived yet. Do you hold the truck?

I built this after reading [Our vision of building an Intelligent Control Center for Fulfilment](https://jobs.picnic.app/en/blogs/our-vision-of-building-an-intelligent-control-center-for-fulfilment) by Leah Bekkering, published by Picnic Engineering in July 2026. The 17:00 scene is my own example, but the problem is theirs. Picnic had a UX researcher interview the controllers who run its automated fulfilment centre, and one of the three core problems that came out was unclear outcomes. A controller can wait for a product to be restocked and risk a late shipment, or cancel it for the customer and let the truck leave on time, and it is not always obvious afterwards which was right.

The article is open about why this is hard. The effect on the customer only shows up after the truck has left the building, and it is not clear how to weigh "a delivery that arrives late, or a delivery that arrives incomplete". It names simulating a decision before it is taken as a later step in Picnic's plans.

This project tries that step on that one decision:

| Difficulty described in the article | What this project does |
|---|---|
| It is unclear whether waiting was the right call | Plays every wait from 0 to 15 minutes against the same futures and shows the difference |
| The impact appears downstream, after the truck leaves | Follows the truck to the hub, the vans and each customer's delivery window |
| Late and incomplete are hard to weigh against each other | Does not hide the choice in one score: you set the delay risk you accept, and it completes as many orders as it can within that |

Other work shows that both sides of the choice matter:

- **An incomplete order costs more than the missing item.** In data from a large grocery retailer, customers whose online order was not fulfilled as expected took 7.22% longer on average to order again ([Amorim, Eng-Larsson and Rooderkerk, 2025](https://doi.org/10.1016/j.jretai.2025.04.008)).
- **There is little room to be late.** Picnic has described giving customers a [20-minute window](https://jobs.picnic.app/en/blogs/optimal-drop-times-using-machine-learning) on the day of delivery. The simulated customers here get 20-minute windows too.
- **Public transport has the same question.** Whether a bus should wait for a delayed train is known as the delay management problem, and it is also studied as a trade-off between two goals ([Ginkel and Schöbel, 2007](https://doi.org/10.1287/trsc.1070.0212)).

This is an independent project. It is not affiliated with or endorsed by Picnic, and it uses none of their data.

## Results

Measured on 1,000 generated trucks with 3.6 missing orders each on average. Every strategy faces the same trucks and the same 300 futures per truck. The simulator decides on futures of its own and is scored on ones it never saw.

These are results on **synthetic operations**. They show how the strategies compare under the assumptions listed [below](#what-is-real-and-what-is-synthetic), not what a real depot would gain.

| Strategy | Missing orders completed | Risk of a new late customer | New late customers per truck | Extra delay per truck | Trucks above 5% risk | Average hold |
|---|---:|---:|---:|---:|---:|---:|
| Immediate Dispatch | 0% | 0% | 0 | 0 min | 0% | 0 min |
| Fixed Wait (5 min) | 23.0% | 17.7% | 2.21 | 7.0 min | 58.3% | 4.9 min |
| Wait for Everything | 100% | 49.3% | 15.64 | 75.2 min | 87.7% | 11.3 min |
| Buffer-Based | 33.5% | 9.0% | 0.58 | 1.6 min | 59.0% | 5.1 min |
| **Simulator (5% limit)** | **23.7%** | **1.5%** | **0.05** | **0.1 min** | **5.3%** | **3.1 min** |
| Perfect foresight | 62.0% | 0% | 0 | 0.04 min | 0% | 6.9 min |

- **Risk** is the chance that waiting makes at least one customer late who would have been on time had the truck left at once.
- **Extra delay** is the added time past the delivery window, summed over all customers on the truck.
- **Buffer-Based** waits as long as the idle time expected at the hub.
- **Perfect foresight** knows the future. It is an upper bound, not a usable rule.

![Completed orders against risk for each strategy](results/tradeoff.png)

### Does it complete more orders at the same delay risk?

Yes. With the simulator's tolerance set so that its average risk equals that of the simple rule:

| Compared with | Average risk | Simple rule completes | Simulator completes | Gain (95% interval) |
|---|---:|---:|---:|---:|
| Buffer-Based | 9.0% | 33.5% | 44.6% | +33% (29 to 37%) |
| Fixed Wait | 17.7% | 23.0% | 57.5% | +150% (138 to 165%) |

### Does it cause fewer delays at the same completion rate?

Yes. With the tolerance set so that both complete the same share of missing orders:

| Compared with | Both complete | Simple rule, new late per truck | Simulator, new late per truck | Reduction (95% interval) |
|---|---:|---:|---:|---:|
| Buffer-Based | 33.5% | 0.58 | 0.21 | 64% (60 to 68%) |
| Fixed Wait | 23.0% | 2.21 | 0.05 | 98% (97 to 98%) |

### When do simple strategies win?

- **When a late customer matters little.** At the 5% limit the simulator is cautious and completes fewer orders than Buffer-Based (23.7% against 33.5%). Count one completed order as 1 point and charge a price for each new late customer. At their default settings, Wait for Everything scores best at a price of 0 to 0.1, Buffer-Based at 0.25 to 0.5, and the simulator from 1 upwards.
- **When there is plenty of slack at the hub.** With 10 minutes or more, a fixed 5 minute wait carries only 0.4% risk, and Buffer-Based completes 77.0% at 8.0% risk against 62.7% at 2.9% for the simulator.
- **When there is almost no slack.** Below 2 minutes the simulator completes 0.3% of missing orders. Leaving immediately is just as good and needs no model.
- **Often it makes no difference.** Immediate Dispatch gives the same result as the simulator on 53% of the trucks.

Truck by truck, Buffer-Based is better on both measures on 0.1% of trucks, equal on 27%, worse on 26%, and on the other 47% it trades more completed orders for more risk or the reverse.

### What happens when the forecasts are wrong?

The simulator keeps deciding with its original forecast while reality differs (250 trucks):

| Reality compared with the forecast | Simulator completes | Simulator risk | Trucks above 5% risk | Buffer-Based risk |
|---|---:|---:|---:|---:|
| Forecast correct | 23.2% | 1.5% | 5.2% | 8.7% |
| Preparation takes 1.5 times as long | 12.3% | 2.4% | 20.0% | 9.6% |
| Preparation takes 2 times as long | 6.1% | 2.6% | 21.6% | 9.9% |
| Traffic delay 1.5 times as large | 23.2% | 8.8% | 46.0% | 25.0% |
| Traffic delay 2 times as large | 23.2% | 16.8% | 48.0% | 38.6% |

Late products mostly cost completed orders. **Underestimated traffic is the real weakness: the 5% limit no longer holds.** The simulator still carries less risk than Buffer-Based, but its promise is only as good as its traffic forecast.

![Risk and completed orders when preparation or traffic forecasts are wrong](results/forecast_errors.png)

### How long does a decision take?

**23 ms** at the median and 26 ms at the 95th percentile, for 1,000 futures and 16 waits (110 decisions, Apple M1, one process). Running the same work through the SimPy model would take about 5.9 seconds.

The full numbers are in [`results/`](results).

## The app

| Operations Dashboard | Live Route Simulation | Experiment Lab |
|---|---|---|
| ![Trucks at the depot with a recommendation for each](docs/operations.jpg) | ![Two maps: dispatch now and wait, in the same future](docs/live-routes.jpg) | ![Strategies compared on generated trucks](docs/experiment-lab.jpg) |
| Every truck about to leave, what it is missing and what to do. | The same future twice, side by side: leave now, or wait. Click a customer to compare delivery times. | Compare strategies on generated trucks or your own CSV, and download the results. |

The fourth screen, the **Decision Simulator**, is at the top of this page. You can change the risk tolerance and the product forecasts there and see the advice change.

## Run it

The [live demo](https://kaankuzu1.github.io/dispatch-decision-simulator/) needs no setup. It loads the same Python engine into the page with [Pyodide](https://pyodide.org), so there is no server behind it, and decisions and experiments last until you reload. Decisions take longer there than on a server (about 0.1 seconds instead of 23 ms).

To run the full app with stored decisions and experiments, use one of the options below.

With Docker (includes PostgreSQL):

```bash
docker compose up --build
```

Without Docker you need [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer. This uses a local SQLite file:

```bash
cd frontend && npm ci && npm run build
```

```bash
cd backend && uv run python -m dispatchsim
```

Then open http://localhost:8470. The map background comes from OpenFreeMap and needs an internet connection; everything else runs locally.

Tests, from `backend` and `frontend`:

```bash
uv run pytest
```

```bash
npm test
```

Reproduce the results, from `backend`:

```bash
uv run python -m scripts.run_benchmark
```

```bash
uv run python -m scripts.validate_routing
```

The second command downloads the public Solomon and Amazon samples (about 5 MB).

## How it works

```
missing products ─► loading ─► truck ─► hub ─► vans ─► customers
      forecast                 traffic   unload   routes   delivery windows
```

1. **Draw futures.** One future fixes every uncertain quantity: preparation times, trip, traffic, unloading, every van leg and every doorstep.
2. **Replay the same futures for every wait.** Two options are compared under identical luck, so the difference between them comes only from the decision. A customer who would have been late anyway is never blamed on waiting.
3. **Leave early when possible.** "Wait up to 5 minutes" means the truck goes as soon as the products worth waiting for are on board. A product counts as worth waiting for if it makes the limit in at least 10% of futures.
4. **Choose.** Take the wait that completes the most orders with risk at or below your limit (5% by default) and average extra delay at or below 10 minutes. Leaving now is always allowed.

The engine is written twice: a plain [SimPy](https://simpy.readthedocs.io) model that is easy to read ([`des.py`](backend/dispatchsim/des.py)) and a vectorised NumPy version that is fast enough to use live ([`engine.py`](backend/dispatchsim/engine.py)). Tests require both to give the same answers, and both to reproduce a small example worked out by hand.

There is no machine learning. Forecasts are triangular distributions (earliest, most likely, latest).

| Folder | Contents |
|---|---|
| `backend/dispatchsim` | Simulation, optimiser, strategies, route solver, FastAPI service, browser demo entry point |
| `backend/scripts` | Benchmark, routing validation, network builder, demo builder |
| `frontend` | React and TypeScript app with MapLibre and ECharts |
| `results` | Output of the benchmark and the routing validation |

## What is real and what is synthetic

| Part | Source |
|---|---|
| Streets, driving times and road geometry around Eindhoven | **Real**: OpenStreetMap and OSRM |
| Depot and hub locations, customers, order counts | Synthetic, placed on real streets |
| Missing products and preparation times | Synthetic |
| Traffic, unloading and doorstep times, hub slack, delivery windows | Synthetic assumptions |
| Route solver and delivery timing checks | **Real** public data: Solomon and the Amazon Last Mile challenge |

The public data checks the routes, not the waiting decision. No public data set covers missing products at a loading dock.

**Solomon benchmarks** (10 seconds each, compared with the best known solutions [listed by SINTEF](https://www.sintef.no/projectweb/top/vrptw/100-customers/)): C101, C201 and R101 match the best known solution. R201 and RC201 use the same number of vehicles with 0.6% more distance. RC101 needs 15 vehicles where 14 is possible.

**Amazon Last Mile sample** (13 routes, 2,038 stops): the solver's routes need 11% less driving time than the drivers' own sequences, though drivers may weigh things this model does not see. Replaying the drivers' sequences meets 126 of 128 delivery windows. Median planned service time is 1.2 minutes, so the 1 to 5 minutes assumed here is on the high side.

## Limitations

- The simulator decides with the same kind of model that generates the test futures. The forecast-error results above show what happens when that model is wrong in two specific ways; real operations will be wrong in others.
- Each truck is decided on its own. Trucks do not compete for staff, docks or vans.
- Van routes are fixed once planned. A late truck does not trigger re-routing.
- The risk limit applies to the estimate from 1,000 futures. A recommendation right at the limit can turn out slightly above it, which is why 5.3% of trucks do.

## Data credits

- Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the [ODbL](https://opendatacommons.org/licenses/odbl/). `backend/dispatchsim/data/eindhoven.json` is derived from it and is under the same licence.
- Driving times and geometry: [OSRM](https://project-osrm.org). Map tiles: [OpenFreeMap](https://openfreemap.org) and [OpenMapTiles](https://openmaptiles.org).
- [Solomon VRPTW instances](https://www.sintef.no/projectweb/top/vrptw/), and the [2021 Amazon Last Mile Routing Research Challenge data set](https://registry.opendata.aws/amazon-last-mile-challenges/) (CC BY-NC 4.0). Both are downloaded by the validation script and are not part of this repository.
