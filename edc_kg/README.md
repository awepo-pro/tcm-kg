# run

1. install [uv](https://docs.astral.sh/uv/getting-started/installation/#installation-methods)

2. initialize and enter virtual environment 

```bash
uv venv .venv
source ~/.venv/bin/activate
```

3. install `make` for automation

4. enter api key in file `.env`, if you want to use LLM, say deepseek

```
{
    "DEEPSEEK_API_KEY": "..."
}
```

4. run the program by 

```
make build_kg
```

# neoj4 database
tcmteachbook2 -> 中药学-中医药出版社 十版 大学教材
tchteachbook3 -> 04中医基础理论
