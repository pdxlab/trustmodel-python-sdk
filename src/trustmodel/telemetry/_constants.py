"""
OpenInference semantic convention attribute keys.

Reference for the OTLP → agentic trace converter on the gateway side.
"""

# Span classification
OPENINFERENCE_SPAN_KIND = "openinference.span.kind"

# LLM attributes
LLM_MODEL_NAME = "llm.model_name"
LLM_TOKEN_COUNT_PROMPT = "llm.token_count.prompt"
LLM_TOKEN_COUNT_COMPLETION = "llm.token_count.completion"
LLM_OUTPUT_MESSAGES = "llm.output_messages"
LLM_INPUT_MESSAGES = "llm.input_messages"
LLM_INVOCATION_PARAMETERS = "llm.invocation_parameters"

# Tool attributes
TOOL_NAME = "tool.name"
TOOL_PARAMETERS = "tool.parameters"
TOOL_DESCRIPTION = "tool.description"

# I/O attributes
INPUT_VALUE = "input.value"
INPUT_MIME_TYPE = "input.mime_type"
OUTPUT_VALUE = "output.value"
OUTPUT_MIME_TYPE = "output.mime_type"

# Retriever attributes
RETRIEVAL_DOCUMENTS = "retrieval.documents"

# Embedding attributes
EMBEDDING_MODEL_NAME = "embedding.model_name"
