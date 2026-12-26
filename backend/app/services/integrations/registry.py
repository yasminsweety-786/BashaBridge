"""Registry of all external service integration adapters."""

from __future__ import annotations

from typing import Dict, List

from app.services.integrations.base import ExternalServiceAdapter
from app.services.integrations.http_adapters import ConfigurableHttpServiceAdapter


def build_integration_registry() -> Dict[str, ExternalServiceAdapter]:
    return {
        "appointment": ConfigurableHttpServiceAdapter(
            service_key="appointment",
            display_name="Appointment Booking API (Hospital / Clinic / Service)",
            url_env="EXTERNAL_APPOINTMENT_API_URL",
            api_key_env="EXTERNAL_APPOINTMENT_API_KEY",
            provider_name_env="EXTERNAL_APPOINTMENT_PROVIDER_NAME",
            default_provider_label="External Appointment Provider",
            availability_path="/appointments/availability",
            execute_path="/appointments/book",
        ),
        "travel": ConfigurableHttpServiceAdapter(
            service_key="travel",
            display_name="Travel Reservation API (Train / Bus / Flight)",
            url_env="EXTERNAL_TRAVEL_API_URL",
            api_key_env="EXTERNAL_TRAVEL_API_KEY",
            provider_name_env="EXTERNAL_TRAVEL_PROVIDER_NAME",
            default_provider_label="External Travel Provider",
            availability_path="/travel/search",
            execute_path="/travel/book",
        ),
        "order_status": ConfigurableHttpServiceAdapter(
            service_key="order_status",
            display_name="Order Tracking API",
            url_env="EXTERNAL_ORDER_API_URL",
            api_key_env="EXTERNAL_ORDER_API_KEY",
            provider_name_env="EXTERNAL_ORDER_PROVIDER_NAME",
            default_provider_label="External Order Provider",
            availability_path="/orders/status",
            execute_path="/orders/lookup",
        ),
        "complaint": ConfigurableHttpServiceAdapter(
            service_key="complaint",
            display_name="Complaint / Ticketing API",
            url_env="EXTERNAL_COMPLAINT_API_URL",
            api_key_env="EXTERNAL_COMPLAINT_API_KEY",
            provider_name_env="EXTERNAL_COMPLAINT_PROVIDER_NAME",
            default_provider_label="External Complaint Provider",
            availability_path="/complaints/categories",
            execute_path="/complaints",
        ),
        "food": ConfigurableHttpServiceAdapter(
            service_key="food",
            display_name="Food Ordering & Restaurant Discovery API",
            url_env="EXTERNAL_FOOD_API_URL",
            api_key_env="EXTERNAL_FOOD_API_KEY",
            provider_name_env="EXTERNAL_FOOD_PROVIDER_NAME",
            default_provider_label="External Food Ordering Provider",
            availability_path="/food/availability",
            search_path="/food/search",
            quote_path="/food/quote",
            execute_path="/food/orders",
        ),
        "grocery": ConfigurableHttpServiceAdapter(
            service_key="grocery",
            display_name="Grocery Store & Product Ordering API",
            url_env="EXTERNAL_GROCERY_API_URL",
            api_key_env="EXTERNAL_GROCERY_API_KEY",
            provider_name_env="EXTERNAL_GROCERY_PROVIDER_NAME",
            default_provider_label="External Grocery Provider",
            availability_path="/grocery/availability",
            search_path="/grocery/search",
            quote_path="/grocery/quote",
            execute_path="/grocery/orders",
        ),
        "shopping": ConfigurableHttpServiceAdapter(
            service_key="shopping",
            display_name="Online Shopping & Merchant API",
            url_env="EXTERNAL_SHOPPING_API_URL",
            api_key_env="EXTERNAL_SHOPPING_API_KEY",
            provider_name_env="EXTERNAL_SHOPPING_PROVIDER_NAME",
            default_provider_label="External Shopping Provider",
            availability_path="/shopping/availability",
            search_path="/shopping/search",
            quote_path="/shopping/quote",
            execute_path="/shopping/orders",
        ),
        "fashion": ConfigurableHttpServiceAdapter(
            service_key="fashion",
            display_name="Fashion & Apparel Shopping API",
            url_env="EXTERNAL_FASHION_API_URL",
            api_key_env="EXTERNAL_FASHION_API_KEY",
            provider_name_env="EXTERNAL_FASHION_PROVIDER_NAME",
            default_provider_label="External Fashion Provider",
            availability_path="/fashion/availability",
            search_path="/fashion/search",
            quote_path="/fashion/quote",
            execute_path="/fashion/orders",
        ),
        "ride": ConfigurableHttpServiceAdapter(
            service_key="ride",
            display_name="Ride & Local Transport API (Cab / Auto / Bike)",
            url_env="EXTERNAL_RIDE_API_URL",
            api_key_env="EXTERNAL_RIDE_API_KEY",
            provider_name_env="EXTERNAL_RIDE_PROVIDER_NAME",
            default_provider_label="External Ride Provider",
            availability_path="/rides/estimate",
            search_path="/rides/options",
            quote_path="/rides/quote",
            execute_path="/rides/book",
        ),
        "movie_event": ConfigurableHttpServiceAdapter(
            service_key="movie_event",
            display_name="Movie & Event Ticketing API",
            url_env="EXTERNAL_MOVIE_API_URL",
            api_key_env="EXTERNAL_MOVIE_API_KEY",
            provider_name_env="EXTERNAL_MOVIE_PROVIDER_NAME",
            default_provider_label="External Ticketing Provider",
            availability_path="/events/showtimes",
            search_path="/events/search",
            quote_path="/events/quote",
            execute_path="/events/book",
        ),
    }


def get_integration_adapter(service_key: str) -> ExternalServiceAdapter:
    registry = build_integration_registry()
    if service_key not in registry:
        raise KeyError(f"Unknown integration service key: {service_key}")
    return registry[service_key]


def get_integration_status_report() -> List[dict]:
    registry = build_integration_registry()
    return [adapter.get_descriptor().to_dict() for adapter in registry.values()]
