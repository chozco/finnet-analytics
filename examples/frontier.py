"""From which loss of private credit a system breaks, and from which one the network matters. It needs no files."""

from datetime import date

from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.contracts import Everyone, PrivateCreditLoss
from finnet_analytics.runners import Scenario, Settings, run_curve
from finnet_analytics.summaries import Measure, curve_table, frontier

month = date(2024, 3, 31)
credit = Scenario(
    name="loss of private credit",
    growing=(PrivateCreditLoss(target=Everyone(), fraction=1.0),),  # as it is at size 1
    exercise_central_bank_puts=None,
)
settings = Settings(
    seed=42,
    ensemble_size=200,
    target_density=0.1,
    other_liabilities_rank="pari_passu",
    tolerance=1e-9,
    max_iterations=10_000,
)
curve = run_curve(
    SyntheticConnector(seed=7, institutions=20),
    credit,
    month,
    month,  # the cutoff: nothing after it is used
    sizes=[size / 100 for size in range(1, 101)],
    price_impacts=(),
    settings=settings,
)

for question, measure, at_least in [
    ("the first default", Measure.DEFAULTS, 1),
    ("half of the equity", Measure.TOTAL_LOSS, 0.5),
    ("the network adds a default", Measure.DEFAULTS_ADDED_BY_NETWORK, 1),
]:
    (found,) = frontier(curve, month, measure=measure, at_least=at_least, line="sparse", group=None)
    ends = f"{found.p97_5.size} to {found.p02_5.size}"
    print(f"{question}: {found.median.size} ({ends}), and goes back: {found.median.falls_back}")

print(curve_table(curve, month).height, "figures in the table")
