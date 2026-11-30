from ytbs_workers.security import CredentialStore

from .ai_generator import (
    AICancelledError,
    AIDescriptionService,
    AIGenerationError,
    AIProvider,
    ChunkCallback,
    DescriptionGenerationRequest,
    DescriptionGenerationResult,
    DiscoveredModel,
    ModelConfig,
    PromptTemplate,
    ProviderConnectionResult,
    ProviderType,
)
from .batch_engine import BatchGenerationOrchestrator, BatchJobController, BatchProgressSnapshot
from .diff_utils import DiffLine, compute_line_diff, render_diff_html
from .generation_engine import (
    DescriptionGenerationEngine,
    GenerationJobParams,
    SingleGenerationOutcome,
)
from .prompt_studio import (
    DEFAULT_MUSIC_SYSTEM_PROMPT,
    PROMPT_VARIABLES,
    PromptContext,
    PromptResolutionError,
    PromptResolver,
    ResolvedPromptPreview,
)
from .providers import (
    DEFAULT_LM_STUDIO_BASE_URL,
    DEFAULT_OLLAMA_BASE_URL,
    LMStudioProvider,
    MockAIProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
)
from .template_engine import (
    SUPPORTED_VARIABLES,
    DescriptionTemplateEngine,
    TemplateContext,
    TemplateRenderError,
    TemplateValidationResult,
    compose_template_with_affixes,
    compute_clean_title,
    extract_srt_plain_text,
    split_template_affixes,
)


def create_default_ai_service(
    credential_store: CredentialStore | None = None,
) -> AIDescriptionService:
    """Create an AIDescriptionService pre-registered with all built-in Phase 2 providers."""
    service = AIDescriptionService(credential_store=credential_store)
    service.register_provider(MockAIProvider())
    service.register_provider(OllamaProvider())
    service.register_provider(LMStudioProvider())
    service.register_provider(OpenAICompatibleProvider())
    return service


__all__ = [
    "AICancelledError",
    "AIDescriptionService",
    "AIGenerationError",
    "AIProvider",
    "BatchGenerationOrchestrator",
    "BatchJobController",
    "BatchProgressSnapshot",
    "ChunkCallback",
    "DEFAULT_LM_STUDIO_BASE_URL",
    "DEFAULT_MUSIC_SYSTEM_PROMPT",
    "DEFAULT_OLLAMA_BASE_URL",
    "DescriptionGenerationEngine",
    "DescriptionGenerationRequest",
    "DescriptionGenerationResult",
    "DescriptionTemplateEngine",
    "DiffLine",
    "DiscoveredModel",
    "GenerationJobParams",
    "LMStudioProvider",
    "MockAIProvider",
    "ModelConfig",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "PROMPT_VARIABLES",
    "PromptContext",
    "PromptResolutionError",
    "PromptResolver",
    "PromptTemplate",
    "ProviderConnectionResult",
    "ProviderType",
    "ResolvedPromptPreview",
    "SUPPORTED_VARIABLES",
    "SingleGenerationOutcome",
    "TemplateContext",
    "TemplateRenderError",
    "TemplateValidationResult",
    "compute_line_diff",
    "create_default_ai_service",
    "render_diff_html",
]
