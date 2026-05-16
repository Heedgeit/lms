import os
from dotenv import load_dotenv

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

# Warn loudly at startup but don't crash — the grading function will surface
# a clear error to the user if a submission is attempted without the key.
if not GROQ_API_KEY:
    import warnings
    warnings.warn(
        "GROQ_API_KEY is not set. AI grading will be unavailable until "
        "the key is added to your environment variables or .env file.",
        RuntimeWarning,
        stacklevel=1,
    )
