"""
Auto-detect and install OpenInference instrumentors.

Each instrumentor wraps a specific AI library (OpenAI, Anthropic, LangChain, etc.)
to emit OTel spans with OpenInference semantic attributes.
"""

from __future__ import annotations

import logging
from typing import List

logger = logging.getLogger(__name__)

# (module_path, class_name) — order doesn't matter
_KNOWN_INSTRUMENTORS = [
    ("openinference.instrumentation.openai", "OpenAIInstrumentor"),
    ("openinference.instrumentation.anthropic", "AnthropicInstrumentor"),
    ("openinference.instrumentation.langchain", "LangChainInstrumentor"),
    ("openinference.instrumentation.llama_index", "LlamaIndexInstrumentor"),
    ("openinference.instrumentation.bedrock", "BedrockInstrumentor"),
    ("openinference.instrumentation.mistralai", "MistralAIInstrumentor"),
    ("openinference.instrumentation.groq", "GroqInstrumentor"),
    ("openinference.instrumentation.crewai", "CrewAIInstrumentor"),
    ("openinference.instrumentation.vertexai", "VertexAIInstrumentor"),
    ("openinference.instrumentation.dspy", "DSPyInstrumentor"),
]


def install_instrumentors() -> List[str]:
    """
    Attempt to import and instrument each known OpenInference instrumentor.

    Only instrumentors whose packages are installed will be activated.
    Failures are logged and silently skipped — never crash the customer's app.

    Returns:
        List of successfully installed instrumentor names.
    """
    installed = []
    for module_path, class_name in _KNOWN_INSTRUMENTORS:
        try:
            module = __import__(module_path, fromlist=[class_name])
            instrumentor_cls = getattr(module, class_name)
            instrumentor_cls().instrument()
            installed.append(class_name)
            logger.debug("TrustModel telemetry: installed %s", class_name)
        except ImportError:
            # Package not installed — expected, skip silently
            pass
        except Exception:
            logger.debug("TrustModel telemetry: failed to install %s", class_name, exc_info=True)
    return installed
