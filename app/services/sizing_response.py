"""Present calculator facts without asking a model to rewrite numeric results."""

from app.schemas import PositionSizeRequest, PositionSizeResult


def position_size_response(request: PositionSizeRequest, result: PositionSizeResult) -> str:
    lines = [
        "**Trading Agent: Position size**",
        "",
        f"Risk: {request.risk_percent}% of {request.account_equity} = {result.risk_amount}",
        f"Stop distance: {result.stop_distance}",
        f"Quantity: {result.quantity} units (based on your supplied value per price unit)",
    ]
    if result.planned_r is not None:
        lines.append(f"Planned reward/risk: {result.planned_r}R")
    lines.extend([
        "",
        "Amounts use the supplied account-currency basis. Broker contract, spread, fees, "
        "and slippage are not verified by this calculation.",
        "Nothing was saved and no order was submitted.",
    ])
    return "\n".join(lines)
