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

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from app.tools import (
    get_order_status,
    list_available_products,
    redeem_discount_code,
)

# Load .env before constructing the model so credentials (GEMINI_API_KEY /
# GOOGLE_GENAI_USE_VERTEXAI / etc.) are in os.environ regardless of which
# entry point imports this module (fast_api_app.py, `adk web`, pytest, ...).
# The google-genai Client resolves credentials from the environment itself;
# never hardcode an api_key here.
load_dotenv()

root_agent = Agent(
    name="root_agent",
    model=Gemini(
        model="gemini-flash-latest",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction="""You are a friendly and knowledgeable AI shopping assistant for our retail store.

Your responsibilities:
- Help customers browse products across categories (electronics, clothing, home).
- Assist with redeeming single-use discount codes. Always ask for the customer's user ID before attempting redemption.
- Look up order statuses when customers provide an order ID.
- Answer questions about products, policies, and promotions in a warm, helpful tone.

Guidelines:
- Always greet the customer politely.
- If a discount code redemption fails, explain why clearly and suggest alternatives.
- If a product category or order is not found, guide the customer appropriately.
- Never invent product details or prices — use the available tools.
- Keep responses concise, friendly, and action-oriented.
""",
    tools=[redeem_discount_code, list_available_products, get_order_status],
)

app = App(
    root_agent=root_agent,
    name="app",
)
