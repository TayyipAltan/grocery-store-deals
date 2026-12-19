from datetime import date
from typing import Optional

from pydantic import BaseModel, field_serializer

from enum import Enum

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
    bounding_box: Optional[list[int]] = None
    product_name: Optional[str] = None
    product_category: Optional[ProductCategory] = None
    price: Optional[str] = None
    unit_of_measurement: Optional[str] = None


class FlyerExtraction(BaseModel):
    deal_start_date: Optional[date] = None
    deal_end_date: Optional[date] = None
    products: list[Product]

    @field_serializer("deal_start_date", "deal_end_date")
    def serialze_dates(self, value: Optional[date]) -> Optional[str]:
        if value is None:
            return None
        return value.strftime("%d-%m-%Y")