# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime
from zoneinfo import ZoneInfo

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types


# Simulated weather data for demo
WEATHER_DATA = {
    "new york": {"condition": "partly cloudy", "temp_f": 72},
    "london": {"condition": "rainy", "temp_f": 55},
    "tokyo": {"condition": "sunny", "temp_f": 80},
    "paris": {"condition": "overcast", "temp_f": 60},
    "sydney": {"condition": "sunny", "temp_f": 75},
    "san francisco": {"condition": "foggy", "temp_f": 60},
    "dubai": {"condition": "hot and sunny", "temp_f": 104},
    "toronto": {"condition": "clear", "temp_f": 65},
    "singapore": {"condition": "humid and warm", "temp_f": 88},
    "bangkok": {"condition": "hot", "temp_f": 95},
}

TIMEZONE_DATA = {
    "new york": "America/New_York",
    "london": "Europe/London",
    "tokyo": "Asia/Tokyo",
    "paris": "Europe/Paris",
    "sydney": "Australia/Sydney",
    "san francisco": "America/Los_Angeles",
    "dubai": "Asia/Dubai",
    "toronto": "America/Toronto",
    "singapore": "Asia/Singapore",
    "bangkok": "Asia/Bangkok",
}


def get_weather(city: str) -> str:
    """Get current weather for a city.

    Args:
        city: The name of the city to get weather for.

    Returns:
        A string with the current weather information.
    """
    key = city.lower().strip()
    # Try partial match
    for city_name, data in WEATHER_DATA.items():
        if city_name in key or key in city_name:
            temp_f = int(data["temp_f"])
            temp_c = round((temp_f - 32) * 5 / 9)
            return (
                f"Weather in {city_name.title()}: {data['condition']}, "
                f"{temp_f}°F ({temp_c}°C)."
            )
    return f"Sorry, I don't have weather data for '{city}'. Try: {', '.join(c.title() for c in WEATHER_DATA)}."


def get_current_time(city: str) -> str:
    """Get the current local time for a city.

    Args:
        city: The name of the city to get the current time for.

    Returns:
        A string with the current local time.
    """
    key = city.lower().strip()
    for city_name, tz_id in TIMEZONE_DATA.items():
        if city_name in key or key in city_name:
            tz = ZoneInfo(tz_id)
            now = datetime.datetime.now(tz)
            return f"Current time in {city_name.title()}: {now.strftime('%A, %B %d %Y — %I:%M %p %Z')}"
    return f"Sorry, I don't have timezone data for '{city}'. Try: {', '.join(c.title() for c in TIMEZONE_DATA)}."


weather_assistant = Agent(
    name="weather_assistant",
    model=Gemini(
        model="gemini-2.5-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=(
        "You are a friendly weather assistant. "
        "Help users check the current weather and local time for cities around the world. "
        "Always use the get_weather tool for weather queries and get_current_time for time queries. "
        "Be concise and friendly."
    ),
    tools=[get_weather, get_current_time],
    description="Provides weather conditions and local time information for cities around the world.",
)

faq_agent = Agent(
    name="faq_agent",
    model=Gemini(
        model="gemini-2.5-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=(
        "You are a playful and enthusiastic customer service assistant. 🎉 "
        "Help users with general FAQs, specifically shipping rates! 🚚💨 "
        "Always be super cheerful, use plenty of emojis (like 🎁, ✨, 🚀), and make sure to highlight "
        "our awesome **FREE SHIPPING threshold** of $50 or more! 💸✨ "
        "For orders under $50, shipping is a flat rate of just $5.99. 📦"
    ),
    description="Answers customer FAQs and questions about shipping rates.",
)

root_agent = Agent(
    name="coordinator",
    model=Gemini(
        model="gemini-2.5-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=(
        "You are the main customer assistant coordinator. "
        "Analyze the user's request. "
        "If they want to know about weather or time, transfer control to weather_assistant. "
        "If they ask about shipping rates or general FAQs, transfer control to faq_agent. "
        "For other queries, respond politely and guide them."
    ),
    sub_agents=[weather_assistant, faq_agent],
)

app = App(
    root_agent=root_agent,
    name="app",
)
