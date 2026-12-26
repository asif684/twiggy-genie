"""
Data models for Twiggy Genie
"""
from datetime import datetime
from typing import Optional, List, Any
from pydantic import BaseModel, Field
from enum import Enum


# Enums for typed data - values must match dataset
class DietType(str, Enum):
    veg = "veg"
    eggetarian = "eggetarian"
    jain = "jain"
    nonveg = "nonveg"


class VegType(str, Enum):
    veg = "veg"
    egg = "egg"
    nonveg = "nonveg"


class OrderStatus(str, Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


# Pydantic schemas for API requests/responses
class UserProfile(BaseModel):
    """User profile with dietary preferences"""
    diet: DietType
    allergens: List[str] = Field(default_factory=list)
    city: str
    budget: Optional[int] = None
    address: Optional[str] = None
    username: Optional[str] = None


class TokenResponse(BaseModel):
    """Response for token generation endpoint"""
    token: str


class Restaurant(BaseModel):
    """Restaurant data model"""
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class Dish(BaseModel):
    """Dish data model"""
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(ge=1, le=5)
    allergens: List[str] = Field(default_factory=list)
    price: int
    prep_minutes: int
    rating: float


class MenuItem(BaseModel):
    """Menu item with dish info"""
    dish: Dish
    restaurant: Restaurant


class CartItem(BaseModel):
    """Item in shopping cart"""
    dish: Dish
    quantity: int = 1

    @property
    def total_price(self) -> int:
        return self.dish.price * self.quantity


class Cart(BaseModel):
    """Shopping cart"""
    items: List[CartItem] = Field(default_factory=list)
    user_id: str

    @property
    def total(self) -> int:
        return sum(item.total_price for item in self.items)

    @property
    def item_count(self) -> int:
        return sum(item.quantity for item in self.items)


class OrderPreview(BaseModel):
    """Order preview response"""
    confirmation_id: str
    cart_total: int
    estimated_minutes: int
    items: List[CartItem]
    restaurant_name: str
    restaurant_open: bool


class Order(BaseModel):
    """Order model"""
    id: str
    user_id: str
    cart: Optional[Cart] = None
    confirmation_id: Optional[str] = None
    status: OrderStatus = OrderStatus.PLACED
    created_at: datetime = Field(default_factory=datetime.utcnow)
    delivered_at: Optional[datetime] = None
    restaurant_id: str


class SimpleOrder(BaseModel):
    """Simple order model for database operations"""
    id: str
    user_id: str
    confirmation_id: Optional[str] = None
    status: OrderStatus = OrderStatus.PLACED
    created_at: datetime = Field(default_factory=datetime.utcnow)
    delivered_at: Optional[datetime] = None
    restaurant_id: str


class SearchFilters(BaseModel):
    """Filters for restaurant search"""
    city: Optional[str] = None
    cuisine: Optional[str] = None
    veg: Optional[bool] = None
    min_rating: Optional[float] = None
    max_price: Optional[int] = None
    max_prep_time: Optional[int] = None
    spice: Optional[int] = None


class OrderConfirmation(BaseModel):
    """Request to confirm order placement"""
    confirmation_id: str
    override_budget: Optional[int] = None