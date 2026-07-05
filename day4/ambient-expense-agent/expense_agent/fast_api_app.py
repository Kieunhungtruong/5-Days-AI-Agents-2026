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

import contextlib
import os
from collections.abc import AsyncIterator

from a2a.server.tasks import InMemoryTaskStore
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from google.adk.cli.fast_api import get_fast_api_app
from google.adk.runners import Runner
import logging
import json

from expense_agent.app_utils import services
from expense_agent.app_utils.a2a import attach_a2a_routes
from expense_agent.app_utils.telemetry import setup_telemetry
from expense_agent.app_utils.typing import Feedback
from google.genai import types

load_dotenv()
# setup_telemetry()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
allow_origins = (
    os.getenv("ALLOW_ORIGINS", "").split(",") if os.getenv("ALLOW_ORIGINS") else None
)

AGENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    from expense_agent.agent import app as adk_app
    from expense_agent.agent import root_agent

    runner = Runner(
        app=adk_app,
        session_service=services.get_session_service(),
        artifact_service=services.get_artifact_service(),
        auto_create_session=True,
    )
    app.state.runner = runner
    app.state.agent_app_name = adk_app.name
    await attach_a2a_routes(
        app,
        agent=root_agent,
        runner=runner,
        task_store=InMemoryTaskStore(),
        rpc_path=f"/a2a/{adk_app.name}",
    )
    yield


app: FastAPI = get_fast_api_app(
    agents_dir=AGENT_DIR,
    web=True,
    artifact_service_uri=services.ARTIFACT_SERVICE_URI,
    allow_origins=allow_origins,
    session_service_uri=services.SESSION_SERVICE_URI,
    otel_to_cloud=False,
    lifespan=lifespan,
    trigger_sources=["pubsub"],
)
app.title = "ambient-expense-agent"
app.description = "API for interacting with the Agent ambient-expense-agent"


@app.post("/feedback")
def collect_feedback(feedback: Feedback) -> dict[str, str]:
    """Collect and log feedback."""
    logger.info(f"Feedback received: {feedback.model_dump()}")
    return {"status": "success"}


@app.post("/")
async def pubsub_handler(request: Request, response: Response):
    """Handles incoming Pub/Sub messages and feeds them to the workflow."""
    envelope = await request.json()
    if not envelope:
        response.status_code = 400
        return "Bad Request: no payload"
        
    pubsub_message = envelope.get("message")
    if not pubsub_message:
        response.status_code = 400
        return "Bad Request: invalid Pub/Sub message format"
        
    # Normalize subscription to short name
    subscription = envelope.get("subscription", "unknown_sub")
    short_sub_name = subscription.split("/")[-1]
    
    runner = app.state.runner
    app_name = app.state.agent_app_name
    
    # Use short_sub_name as the user_id for readable session records
    session = await runner.session_service.create_session(
        app_name=app_name, 
        user_id=short_sub_name
    )
    
    msg = types.Content(role="user", parts=[types.Part.from_text(text=json.dumps(pubsub_message))])
    
    logger.info(f"Processing Pub/Sub event for subscription: {short_sub_name}")
    async for event in runner.run_async(
        user_id=short_sub_name,
        session_id=session.id,
        new_message=msg
    ):
        pass # the graph processes the event
        
    return {"status": "success"}


# Main execution
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8080)
