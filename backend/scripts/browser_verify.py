"""Run a local browser-test API with reproducible intent proposals."""

import uvicorn
from pydantic import SecretStr

from app.config import Settings
from app.genie_provider import ScriptedProvider
from app.genie_schemas import Intent, IntentKind
from app.main import create_app


def scripted() -> ScriptedProvider:
    return ScriptedProvider(
        {
            "Find Mysore Masala Dosa at Chaat Hub 1.": Intent(
                kind=IntentKind.DISCOVER,
                dish="Mysore Masala Dosa",
                restaurant="Chaat Hub 1",
            ),
            "Make it two.": Intent(kind=IntentKind.QUANTITY, quantity=2),
            "Make it seven.": Intent(kind=IntentKind.QUANTITY, quantity=7),
            "Suggest a sweet dish.": Intent(kind=IntentKind.DISCOVER, preferences=["sweet"]),
            "Which restaurant has the best rating?": Intent(kind=IntentKind.DISCOVER),
            "Show me the menu of that restaurant.": Intent(
                kind=IntentKind.DISCOVER, objective="menu"
            ),
            "Why did you recommend this dish?": Intent(kind=IntentKind.GENERAL),
            "Which dish should I avoid?": Intent(kind=IntentKind.GENERAL),
        }
    )


def app() -> object:
    config = Settings(app_env="test", gemini_api_key=SecretStr("api_key_here"))
    return create_app(config, intent_provider=scripted())


if __name__ == "__main__":
    uvicorn.run("scripts.browser_verify:app", factory=True, host="127.0.0.1", port=18007)
