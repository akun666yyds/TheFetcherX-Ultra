# Intelligent Search Engine for NLP --The Fetcher X
## Install
We use Python 3.10.10 for this program.

Please use the residing directory of this markdown file as working directory.

Please first run the 4 commands sequentially and separatedly:

py -m venv .venv

Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt

## Local RAG usage
To enable local RAG usage, you should run "ingest_unstructured.py" to construct local knowledge base for systematic RAG. The knowledge base directory is ".\data\docs" which contains all the resource files.

## project starting command
uvicorn app:app --reload --port 8000

## Notice
This project is replicable on Windows.

Due to the potential upload trouble caused by size limitation, the local RAG vectorizer model is used as a folder in directory ".\model", namely, the path is ".\model\multilingual-e5-small". It can be downloaded from

https://huggingface.co/intfloat/multilingual-e5-small

Also, you can download it from our Google Drive

https://drive.google.com/file/d/1vhUXMGSiVElogY6qIq282tQi2Gkx_j2H/view?usp=drive_link

if there is network congestion or collapse. The default model directory is using online model, if you want to use local for higher response speed, just download it. Due to data protection, all key values in ".env" are not provided. However you can easily obtain your key values on corresponding websites, and complement these values.

The detailed performance metrics of Fetcher across 3 testsets are concluded in 2 aspects: timing and accuracy. They are 2 work sheets stored in "Evaluation_FetcherISE_with_2_sheets.xlsx".

## Here are all websites for you to apply for necessary API keys:
Doubao Multimodal: https://www.volcengine.com/docs/82379/1593704?lang=zh

Google Search: https://developers.google.com/custom-search/v1/overview?hl=zh-cn

Weather: https://www.weatherapi.com/

Sports: https://www.thesportsdb.com/

Stock & Cryptocurrency: https://www.alphavantage.co/

Transprotation: https://account.heigit.org/manage/key