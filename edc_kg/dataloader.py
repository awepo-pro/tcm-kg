from pathlib import Path
from dataclasses import dataclass
from typing import TextIO


# TODO: return out_path in achat() in chat.py
@dataclass
class DataLoaderResult:
    contents: list[str]
    out_stream: TextIO | None = None
    out_path: Path | None = None
    meta: dict | None = None

    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.out_stream and not self.out_stream.closed:
            self.out_stream.close()

    def __iter__(self):
        for content in self.contents:
            yield content, self.out_stream or self.out_path

    def __getitem__(self, key) -> list[tuple[str, TextIO | None]]:
        con = [(content, self.out_stream) for content in self.contents]
        return con[key]
    
class DataLoader:
    def __init__(
        self,
        batch_size: int = 2000,
    ):
        
        self.batch_size = batch_size
        self.dataset = None
        
    def _text_loader(self, txt_file: Path) -> str:
        with open(txt_file, "r") as target_stream:
            dataset = target_stream.read()
        return dataset

    def _generate_batches(self, dataset: str) -> list[str]:
        return [dataset[i:i+self.batch_size] for i in range(0, len(dataset), self.batch_size)]

    def _run_each(self, file_path: Path) -> list[str]:
        dataset = self._text_loader(file_path)
        return self._generate_batches(dataset)
    
    @staticmethod
    def _flatten_list(nested_list: list) -> list:
        # Recursive function to flatten list  
        def __flatten(a):  
            res = []  
            for x in a:  
                if isinstance(x, list):  
                    res.extend(__flatten(x))  # Recursively flatten nested lists  
                else:  
                    res.append(x)  # Append individual elements  
            return res 
        
        return __flatten(nested_list)

    def run(
            self, 
            *, 
            file_paths: list[Path | str],  
            output_file_paths: list[Path | str] | None = None,
        ) -> list[DataLoaderResult]:

        batch_results = []
        
        if output_file_paths:
            for file, output_file in zip(file_paths, output_file_paths):
                content: list[str] = self._run_each(Path(file))
                batch_results.append(
                DataLoaderResult(content, open(output_file, 'a', encoding='utf-8'))
                )
        else:
            for file in file_paths:
                content = self._run_each(Path(file))
                batch_results.append(DataLoaderResult(content))

        return batch_results
        


# Example usage:
if __name__ == "__main__":
    loader = DataLoader(batch_size=1000)

    batch_results = loader.run(file_paths=["中药学-中医药出版社 十版 大学教材/part_2.jsonl", "中药学-中医药出版社 十版 大学教材/part_1.jsonl"], output_file_paths=['Output/example1.txt', 'Output/example2.txt'])

    for batch in batch_results:
        with batch as b:
            for content, out_stream in b:
                print(f"Processing {out_stream.name}") if out_stream else None
                print(f'{len(content)=}')
