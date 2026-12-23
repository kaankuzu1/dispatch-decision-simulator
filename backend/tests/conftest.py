import pytest

from dispatchsim.model import Customer, Hub, Operation, Product, Traffic, Van, Warehouse, fixed

FIVE = 17 * 60


def clock(text: str) -> float:
    """'17:34' as minutes after the 17:00 planned departure."""
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes) - FIVE


WORKED = {  # customer: (deadline, dispatch now, wait 5)
    "A": ("17:34", "17:30", "17:32"),
    "B": ("17:39", "17:37", "17:39"),
    "C": ("17:48", "17:46", "17:48"),
    "D": ("17:53", "17:53", "17:55"),
    "E": ("18:00", "18:02", "18:04"),
    "F": ("18:06", "18:08", "18:10"),
}


@pytest.fixture
def worked_operation() -> Operation:
    """The worked example with nothing left to chance.

    The truck needs 15 minutes to the hub and 5 to unload, so the van could leave
    at 17:20 but is planned for 17:23. Those 3 idle minutes swallow part of a
    5 minute wait and customers move by only 2.
    """
    stops, at = [], 23.0
    for name, (deadline, now, _) in WORKED.items():
        stops.append(Customer(name, f"order-{name}", clock(now) - at, 0, clock(deadline)))
        at = clock(now)
    calm = Traffic(fixed(0), 0.0, fixed(1), rush_height=0.0)
    return Operation(
        id="worked", truck="Truck", clock_start=FIVE, total_orders=6,
        products=(Product("milk", "Milk", "order-A", fixed(4.5)),),
        vans=(Van("Van 1", 23.0, tuple(stops)),), hub=Hub("Hub", fixed(5)),
        trip=fixed(15), service=fixed(0), warehouse=Warehouse(1, 0.5), traffic=calm,
    )
