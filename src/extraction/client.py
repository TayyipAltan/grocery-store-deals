import os

from pydantic import BaseModel

import json

from PIL import Image
from dotenv import load_dotenv
from google import genai
from google.genai import types

from schemas import FlyerExtraction

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")

def generate_response(
    prompt: str, 
    image: Image.Image, 
    schema: type[BaseModel]
) -> types.GenerateContentResponse:
    """ Generate extraction from an image using the Gemini model."""

    return client.models.generate_content(
        model=GEMINI_MODEL,
        contents = [prompt, image],
        config = types.GenerateContentConfig(
            response_mime_type = "application/json",
            response_schema = schema
        )
    )

