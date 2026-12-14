import typer

from .base import BaseCommand, register_handler

app = typer.Typer()


class RefundCommand(BaseCommand):
    name = "refund"
    TIMEOUT = 30

    def run(self, payment_id: str, *, force: bool = False) -> None: ...

    async def preview(self) -> str: ...

    def _private(self) -> None: ...


@register_handler("payment.created")
def on_created(event: dict) -> None: ...


@app.command("pay")
def pay(amount: int, currency: str = "EUR", *items: str, dry_run: bool = False, **extra: str) -> None: ...


@app.command()
def status() -> None: ...
