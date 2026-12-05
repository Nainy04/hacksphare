"""Typed contracts for everything Gemini returns. Every response is validated against these before use."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

INTENTS = {"new_order", "repeat_last_order", "modify_order", "confirm", "reject", "answer_clarification",
           "cancel_order", "complaint", "price_dispute", "price_inquiry", "general_question", "greeting", "credit_request", "other"}
LANGS = {"urdu", "english", "roman_urdu", "mixed"}
MOD_ACTIONS = {"remove_item", "set_quantity", "add_item", "change_delivery", "replace_item"}


class ExtractedItem(BaseModel):
    raw_text: str = Field(description="Exact words the customer used for this line")
    item: str = Field(description="Item as the customer named it, normalised to a short Roman Urdu/English word, e.g. 'chawal', 'doodh', 'anday'")
    quantity_text: Optional[str] = Field(None, description="Quantity words exactly as spoken/written, e.g. 'dedh dozen', '2 kg', 'paao', 'sadhe teen kilo'")
    quantity: Optional[float] = Field(None, description="Your numeric reading of the quantity, null if not stated")
    unit: Optional[str] = Field(None, description="Unit word used (kg, g, paao, dozen, darjan, pack, litre, piece) or null if none stated")
    brand: Optional[str] = Field(None, description="Brand if mentioned, else null")
    refers_to_history: bool = Field(False, description="True if the customer refers to what they bought before for this item, e.g. 'wohi doodh jo pichli baar liya tha'")
    catalog_sku: Optional[str] = Field(None, description="Best guess SKU from the catalog list, or null")
    confidence: float = Field(0.8, description="0..1 confidence in this line's reading")

    @field_validator("confidence")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return max(0.0, min(1.0, v))


class Modification(BaseModel):
    action: str = Field(description="One of: remove_item, set_quantity, add_item, change_delivery, replace_item")
    item: Optional[str] = Field(None, description="Item affected, as the customer named it")
    quantity_text: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    new_item: Optional[str] = Field(None, description="For replace_item: the new item")
    delivery: Optional[str] = Field(None, description="For change_delivery: 'tomorrow', 'today', a weekday, or a date YYYY-MM-DD")


class ClarificationAnswer(BaseModel):
    kind: str = Field("unclear", description="yes | no | choice | quantity | unclear")
    choice_text: Optional[str] = Field(None, description="If the customer picked an option, the option text")
    quantity: Optional[float] = None


IMAGE_KINDS = {"grocery_list", "food_items", "receipt", "catalogue", "unrelated", "blank", "unreadable"}


class Extraction(BaseModel):
    transcript: str = Field(description="Verbatim transcript of the voice note / text read from the image / the text message, in the script used (Urdu script stays Urdu script)")
    transcript_roman: Optional[str] = Field(None, description="The same transcript in readable Roman Urdu if it contains Urdu script (keep English words in English, do not translate); otherwise null")
    input_relevant: bool = Field(True, description="For images: true only if the image shows a shopping/grocery list, food or grocery products, a grocery receipt or a catalogue/price list. False for selfies, people, animals, landscapes, vehicles, unrelated documents or screenshots, blank images")
    image_kind: Optional[str] = Field(None, description="For images only: grocery_list | food_items | receipt | catalogue | unrelated | blank | unreadable")
    unclear_items: list[str] = Field(default_factory=list, description="Lines or words you could not read with confidence (do not guess them into items)")
    language: str = Field(description="urdu | english | roman_urdu | mixed")
    intent: str = Field(description="See intents list in the instructions")
    items: list[ExtractedItem] = Field(default_factory=list)
    modifications: list[Modification] = Field(default_factory=list)
    clarification_answer: Optional[ClarificationAnswer] = None
    payment_mode: str = Field("unspecified", description="cash | credit | unspecified. 'udhaar', 'khata', 'credit', 'baad mein dunga' mean credit")
    requested_credit_amount: Optional[float] = Field(None, description="Rupee amount if the customer asks for a sum on credit")
    delivery: Optional[str] = None
    summary: str = Field("", description="One-line English summary of what the customer wants")

    @field_validator("intent")
    @classmethod
    def _intent(cls, v: str) -> str:
        v = (v or "other").strip().lower()
        return v if v in INTENTS else "other"

    @field_validator("image_kind")
    @classmethod
    def _kind(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().lower()
        return v if v in IMAGE_KINDS else "unreadable"

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str) -> str:
        v = (v or "mixed").strip().lower().replace(" ", "_")
        return v if v in LANGS else "mixed"
