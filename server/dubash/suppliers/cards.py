"""Role cards, and the code that owns a supplier's prices."""

from datetime import date, timedelta
from pathlib import Path
from random import Random
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CARDS = Path(__file__).parent / "cards"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Languages(Strict):
    start: Literal["Hindi", "English"]
    plan: Literal["stay", "switch_and_return", "mixed"] = "stay"


class Voice(Strict):
    model: Literal["bulbul:v4-flash"]
    speaker: str


class Pricing(Strict):
    opening: int = Field(gt=0)
    floor: int = Field(gt=0)
    floor_with_rival: int | None = Field(default=None, gt=0)
    rival_must_be_below: int | None = None
    step: int = Field(gt=0)
    # Which requests for less it turns down at first, such as [2] for the second one.
    refuses: list[int] = []

    @model_validator(mode="after")
    def check_order(self) -> "Pricing":
        if self.floor > self.opening:
            raise ValueError("floor must not be above opening")
        if self.floor_with_rival and self.floor_with_rival > self.floor:
            raise ValueError("floor_with_rival must not be above floor")
        return self


class Delivery(Strict):
    days: int = Field(ge=0)
    quantity_available: int = Field(gt=0)

    def date_from(self, today: date) -> date:
        return today + timedelta(days=self.days)


class Away(Strict):
    """Puts the phone down for a moment, such as to look up the price."""

    # The reply that this happens in, counted from 1.
    reply: int = Field(gt=0)
    say: str
    seconds: int = Field(gt=0, le=20)


class Behaviour(Strict):
    interrupts: Literal["never", "sometimes", "often"] = "never"
    asks_budget: bool = False
    pushes_for_yes: bool = False
    accepts_recording: bool = True
    # Extra directions for this role, such as being rude or asking for a person.
    scene: str = ""
    # Speaks over Dubash's opening words, before they are complete.
    cuts_opening: bool = False
    # Lines said over Dubash on purpose, in order.
    cut_ins: list[str] = []
    # Questions added by code, one in each reply from the second on.
    asks: list[str] = []
    away: Away | None = None
    # A higher price, given when Dubash repeats the first one that was agreed.
    corrects_to: int | None = Field(default=None, gt=0)
    # Said instead of the first price, to test an unclear answer.
    vague_price: str | None = None


class Later(Strict):
    """How the same supplier is when Dubash calls again at the time it asked for."""

    pricing: Pricing
    delivery: Delivery
    behaviour: Behaviour = Behaviour()


class RoleCard(Strict):
    id: str
    display_name: str
    persona: str
    work: Literal["goods", "repair"] = "goods"
    languages: Languages
    voice: Voice
    pricing: Pricing | None = None
    delivery: Delivery | None = None
    behaviour: Behaviour = Behaviour()
    later: Later | None = None

    @model_validator(mode="after")
    def check_parts(self) -> "RoleCard":
        if (self.pricing is None) != (self.delivery is None):
            raise ValueError("pricing and delivery go together")
        if (self.behaviour.interrupts == "never") != (not self.behaviour.cut_ins):
            raise ValueError("a supplier who interrupts needs cut_ins, and only that supplier")
        return self


# The prices on the cards suit a buyer who pays at most this much.
CARD_LIMIT = 70000
CARD_QUANTITY = 50


def market_of(task_id: str) -> float:
    """Prices are not the same every day. One job has one market, so its suppliers still fit."""
    return Random(task_id).uniform(0.94, 1.02)  # noqa: S311


def fit_to_task(
    card: RoleCard, limit_paise: int, quantity: int, days_left: int, market: float = 1
) -> RoleCard:
    """Practice suppliers must make sense for any task, such as 5 laptops or 500 pens.

    Only code uses the user's limit here, to set sensible prices. The supplier's model
    sees neither the limit nor the task, and Dubash never learns how the prices were set.
    """
    if card.pricing is None or card.delivery is None:
        return card
    # People say whole rupees, except for very cheap things.
    unit = max(100 if limit_paise >= 2000 else 10, 5 * 10 ** (len(str(limit_paise)) - 3))

    def scale(paise: int | None) -> int | None:
        return paise and max(unit, round(paise * market * limit_paise / CARD_LIMIT / unit) * unit)

    pricing = card.pricing.model_copy(
        update={
            name: scale(getattr(card.pricing, name))
            for name in ("opening", "floor", "floor_with_rival", "rival_must_be_below", "step")
        }
    )
    enough = -(-card.delivery.quantity_available * quantity // CARD_QUANTITY)
    delivery = Delivery(
        days=min(card.delivery.days, max(0, days_left)),
        quantity_available=max(card.delivery.quantity_available, enough),
    )
    return card.model_copy(update={"pricing": pricing, "delivery": delivery})


def load_card(card_id: str, again: bool = False) -> RoleCard:
    cards = {path.stem: path for path in CARDS.glob("*.yaml")}
    if card_id not in cards:
        raise KeyError(f"There is no supplier card called {card_id}.")
    card = RoleCard.model_validate(yaml.safe_load(cards[card_id].read_text(encoding="utf-8")))
    if again and card.later:
        later = card.later
        return card.model_copy(
            update={
                "pricing": later.pricing,
                "delivery": later.delivery,
                "behaviour": later.behaviour,
            }
        )
    return card


class PriceBook:
    """Gives the next allowed price. The model never chooses one."""

    def __init__(self, pricing: Pricing) -> None:
        self._pricing = pricing
        self._lowest = pricing.floor
        self.current = pricing.opening
        self._requests = 0

    @property
    def is_final(self) -> bool:
        return self.current == self._lowest

    def stand_by(self, paise: int) -> None:
        self.current = self._lowest = paise

    def hear_rival(self, paise: int) -> None:
        pricing = self._pricing
        below = pricing.rival_must_be_below or pricing.opening
        if pricing.floor_with_rival and 0 < paise < below:
            self._lowest = pricing.floor_with_rival

    def asked_for_less(self) -> int:
        self._requests += 1
        if self._requests in self._pricing.refuses:
            return self.current
        self.current = max(self.current - self._pricing.step, self._lowest)
        return self.current
