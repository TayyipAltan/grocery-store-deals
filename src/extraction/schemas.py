from datetime import date
from enum import Enum

from pydantic import BaseModel, field_serializer


class ProductCategory(str, Enum):
    produce = "produce"
    meat = "meat"
    fish = "fish"
    dairy = "dairy"
    bakery = "bakery"
    frozen = "frozen"
    ready_meals = "ready_meals"
    pantry = "pantry"
    snacks = "snacks"
    beverages = "beverages"
    alcohol = "alcohol"
    household = "household"
    personal_care = "personal_care"
    pet_food = "pet_food"
    baby = "baby"
    electronics = "electronics"
    kitchen = "kitchen"
    garden = "garden"
    clothing = "clothing"
    toys = "toys"
    seasonal = "seasonal"
    other = "other"


class Product(BaseModel):
    is_product_photo: bool
    bounding_box: list[int] | None = None
    product_name: str | None = None
    product_category: ProductCategory | None = None
    price: str | None = None
    unit_of_measurement: str | None = None


class FlyerExtraction(BaseModel):
    deal_start_date: date | None = None
    deal_end_date: date | None = None
    products: list[Product]

    @field_serializer("deal_start_date", "deal_end_date")
    def serialze_dates(self, value: date | None) -> str | None:
        if value is None:
            return None
        return value.strftime("%d-%m-%Y")