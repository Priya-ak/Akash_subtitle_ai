import os
import time
import traceback
from typing import Optional, Tuple

from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

try:
    from huggingface_hub import snapshot_download
except Exception:
    snapshot_download = None


def load_model_and_tokenizer(
    model_name: str,
    cache_dir: Optional[str] = None,
    retries: int = 3,
    delay: int = 5,
) -> Tuple[Optional[AutoTokenizer], Optional[AutoModelForSeq2SeqLM]]:
    """
    Robustly load a tokenizer and model from HuggingFace with retries and local cache fallback.

    - First tries to load from local cache only.
    - If not available, attempts to download via `huggingface_hub.snapshot_download` with retries.
    - If download attempts fail, makes a final attempt to load from cache and returns (None, None)
      if nothing is available.

    This function prints clear error messages but never raises on transient HTTP failures.
    """

    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)

    # Try local-only load first (fast, no network)
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True, cache_dir=cache_dir)
        model = AutoModelForSeq2SeqLM.from_pretrained(model_name, local_files_only=True, cache_dir=cache_dir)
        print(f"Loaded '{model_name}' from local cache ({cache_dir})")
        return tokenizer, model
    except Exception as e:
        print(f"Local cache not found for '{model_name}' or incomplete: {e}")

    # If huggingface_hub is available, try snapshot_download with retries
    if snapshot_download is None:
        print("huggingface_hub not installed; will attempt direct download via transformers with retries.")

    last_exc = None

    for attempt in range(1, retries + 1):
        try:
            print(f"Downloading model '{model_name}' (attempt {attempt}/{retries})...")

            if snapshot_download:
                local_dir = snapshot_download(repo_id=model_name, cache_dir=cache_dir, resume_download=True)
                # load from the downloaded snapshot path
                tokenizer = AutoTokenizer.from_pretrained(local_dir, cache_dir=cache_dir)
                model = AutoModelForSeq2SeqLM.from_pretrained(local_dir, cache_dir=cache_dir)
            else:
                # fallback: let transformers handle the download (no snapshot). This may still raise.
                tokenizer = AutoTokenizer.from_pretrained(model_name, cache_dir=cache_dir)
                model = AutoModelForSeq2SeqLM.from_pretrained(model_name, cache_dir=cache_dir)

            print(f"Successfully downloaded and loaded '{model_name}'")
            return tokenizer, model

        except Exception as e:
            last_exc = e
            tb = traceback.format_exc()
            # Prefer to detect HTTP 503/5xx when possible
            status = None
            try:
                # some exceptions may have response attribute
                status = getattr(e, 'response', None)
                if status is not None and hasattr(status, 'status_code'):
                    status = status.status_code
            except Exception:
                status = None

            if status == 503:
                print(f"Received HTTP 503 Service Unavailable for '{model_name}' (attempt {attempt}).")
            else:
                print(f"Download attempt {attempt} failed for '{model_name}': {e}")

            if attempt < retries:
                wait = delay * (2 ** (attempt - 1))
                print(f"Retrying in {wait} seconds...")
                time.sleep(wait)
            else:
                print(f"All {retries} download attempts failed for '{model_name}'.")
                print("Last error:\n", tb)

    # Final fallback: try load from cache again (in case partial files appeared)
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_name, local_files_only=True, cache_dir=cache_dir)
        model = AutoModelForSeq2SeqLM.from_pretrained(model_name, local_files_only=True, cache_dir=cache_dir)
        print(f"Loaded '{model_name}' from cache after failed downloads.")
        return tokenizer, model
    except Exception as e:
        print(f"Unable to load '{model_name}' from cache after retries: {e}")
        print("The application will continue but translation features may be degraded.")
        return None, None
