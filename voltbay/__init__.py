from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))  # picks up GEMINI_API_KEY from a .env in this folder or a parent
