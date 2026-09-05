#%%
import os
import json

from pathlib import Path

from google.genai import errors
import time

from PIL import Image

from schemas import FlyerExtraction, ProductCategory
from helper_functions import load_prompt
from viz import draw_product_cells, crop_product
from client import generate_response


IMAGE_FOLDER = Path('../../data/test')

ROOT_PATH = Path(__file__).parent.parent.parent

MAX_RETRIES = 10

prompt = load_prompt("flyer_extraction", "v2").format(
    categories=", ".join([category.value for category in ProductCategory]))

# Load image test image
img = Image.open(IMAGE_FOLDER / "a1_story_27062026.jpg")

# retry generation to account for server errors due to regular high model demand
for attempt in range(MAX_RETRIES):
    try:
        response = generate_response(prompt, img, FlyerExtraction)
        extraction: FlyerExtraction = response.parsed
        break

    except errors.ServerError as e:
        # In case it is not due to high demand
        if e.code != 503:
            raise

        if attempt == MAX_RETRIES - 1:
            raise
        
        print("Server error, retrying in 5 seconds...")
        time.sleep(5)

extraction_json = json.dumps(extraction.model_dump(), indent=4)

#%% 
draw_product_cells(img, extraction.products)
# TODO: Write away to correct folder
# %%
crop_product(img, extraction.products[1])