import inspect
import sys
from typing import Any, TextIO, Union
from pydantic import BaseModel, Field

# --- Modern Configuration Check ---
PODEBUG = True


def error_print(
    var: Any, 
    comment: str = "", 
    *,
    out: Union[TextIO, Any] = sys.stderr, # Defaulted to stderr for errors
    attributes: list[str | tuple] | None = None
) -> None:
    """
    Prints the debug information in red text to the terminal.
    """
    # ANSI escape codes for red text
    RED = "\033[91m"
    RESET = "\033[0m"

    # Use the existing logic (wrapped here for the full code requirement)
    output = ready_out(var, comment, attributes=attributes, prefix="ERROR")
    output = f'{RED}{output}{RESET}\n'
    
    out.write(output)

def debug_print(
    var: Any, 
    comment: str = "", 
    *,
    out: Union[TextIO, Any] = sys.stdout,
    attributes: list[str | tuple] | None = None
) -> None:
    # ANSI escape codes for red text
    BLUE = "\033[94m"
    RESET = "\033[0m"

    # Use the existing logic (wrapped here for the full code requirement)
    output = ready_out(var, comment, attributes=attributes, prefix="DEBUG")
    output = f'{BLUE}{output}{RESET}\n'
    out.write(output)

def ready_out(
    var: Any, 
    comment: str = "", 
    *,
    attributes: list[str | tuple] | None = None,
    prefix: str = "DEBUG"
) -> str:
    
    if not PODEBUG:
        return
    
    # Look back two frames if called via error_print, else one
    frame = inspect.currentframe().f_back.f_back 
    if not frame:
        return

    line_no = frame.f_lineno
    code_context = inspect.getframeinfo(frame).code_context
    var_name = "unknown"
    
    if code_context:
        line = code_context[0].strip()
        try:
            # Flexible split to handle different function names
            content = line.split("(", 1)[1]
            var_name = content.rsplit(")", 1)[0].split(",")[0].strip()
        except (IndexError, ValueError):
            var_name = "expr"

    info = f'type={type(var)}, '
    if attributes:
        for attr in attributes:
            if isinstance(attr, str):
                if hasattr(var, attr):
                    val = getattr(var, attr)
                    info += f'{attr}={val}, '
            elif isinstance(attr, tuple):
                func_name = attr[0]
                parameters = attr[1:]
                if hasattr(var, func_name):
                    func = getattr(var, func_name)
                    result = func(*parameters)
                    info += f'{func_name}={result}, '

    var_out = "" if var_name == "''" else f'{var_name}={var}'
    output = f"[{prefix}]: line={line_no}, {comment + ' ' if comment else ''}{var_out} ({info.strip(', ')})"

    return output

class Result_T(BaseModel):
    data: Any = Field(default=None)
    err: str | None = Field(default=None)

    def is_ok(self):
        return not self.err

    def is_err(self):
        return self.err is not None

    def __str__(self):
        """String representation"""
        if self.err is not None:
            return f"Result(err='{self.err}')"
        return str(self.data)
    
    def __repr__(self):
        """Debug representation"""
        if self.err is not None:
            return f"Result(err='{self.err}')"
        return f"Result(data={repr(self.data)})"
    
    def __bool__(self):
        """Boolean evaluation - True if no error"""
        return self.err is None and self.data is not None
    
    def unwrap(self):
        """Get the data - only use when you're sure there's no error"""
        return self.data
    
    def unwrap_or(self, default):
        """Get the data or return default if there's an error"""
        if self.err is not None or not self.data:
            return default
        return self.data
    
    def and_then(self, func) -> "Result_T":
        """Chain operations - only applies func if no error"""
        if self.err is not None:
            return self
        try:
            return func(self.data)
        except Exception as e:
            return Result_T.error(str(e))
        
    @classmethod
    def ok(cls, data) -> "Result_T":
        """Create a successful result"""
        return cls(data=data)
    
    @classmethod
    def error(cls, err: str) -> "Result_T":
        """Create an error result"""
        return cls(err=err)
    
    def __getitem__(self, key):
        return self.data[key]
    
    def __len__(self):
        return len(self.data) if self.data is not None else 0
    
def try_result(operation) -> Result_T:
    try:
        if callable(operation):
            # call it if it's callable
            return Result_T.ok(operation())
        else:
            # if it's already a Result_T, return as-is
            return operation if isinstance(operation, Result_T) else Result_T.ok(operation)
    except Exception as e:
        return Result_T.error(str(e))



# def safe(fn):
#     """Decorator version - wraps function to always return Result"""
#     def wrapper(*args, **kwargs):
#         try:
#             result = fn(*args, **kwargs)
#             if isinstance(result, Result_T):
#                 return result
#             return Result_T(data=result)
#         except Exception as e:
#             return Result_T(err=str(e))
#     return wrapper




# RUN: PODEBUG=1 uv run tools.py
if __name__ == '__main__':


    def _test_try_result():
        def read_file(path):
            # Note this open() doesn't close after finish
            return try_result(lambda: open(path).read())


        def to_upper(s):
            return try_result(lambda: s.upper())


        @safe
        def read_file_upper_unified(path):
            content = try_result(read_file(path))
            
            # error handle
            if content.is_err():
                debug_print(content.err)
                with open(path, 'w') as output:
                    output.write('hi, i am joker')

                return read_file_upper_unified(path)
            
            # use unwrap() before pass into other function
            upper_content = try_result(to_upper(content.unwrap()))
            return upper_content
        

        result1 = read_file_upper_unified("test.txt")
        print(f'Success {result1.unwrap()}' if result1.is_ok() else f'Error {result1}')

        x = try_result(lambda: 10)

        print(x[0])         # None
        print(len(x))   # None
        print(x)            # invoke __str__  


    def _test_debug_print():
        # Test with standard types
        my_list = [i for i in range(5)]
        debug_print(my_list, "Simple list check: ")

        import importlib.util
        TORCH_AVAILABLE = importlib.util.find_spec("torch") is not None

        # Test with Torch (if available)
        if TORCH_AVAILABLE:
            import torch
            weights = torch.randn(3, 2)
            debug_print(weights, "Model weights: ", attributes=['shape', 'stride', ('stride', )])
        else:
            print("Torch not found; skipping tensor test. ")

        # Test with file
        with open('1.txt', 'w') as output:
            debug_print('', 'this is a joke', out=output)

    _test_debug_print()
    _test_try_result()
