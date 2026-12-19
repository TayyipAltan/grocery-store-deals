from pathlib import Path

PROMPTS_DIR = Path(__file__).parents[2] / "prompts"

def load_prompt(name: str, version: str) -> str:
    prompt_path = PROMPTS_DIR / name / f'{version}.txt'
    return prompt_path.read_text(encoding='utf-8')
