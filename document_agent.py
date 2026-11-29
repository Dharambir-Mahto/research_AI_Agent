# document_agent.py
import os
import sys
import subprocess
from pathlib import Path
from langchain.agents import create_agent
from langchain_core.tools import tool

DOC_SCRIPTS_DIR = Path("doc_scripts")
DOC_SCRIPTS_DIR.mkdir(exist_ok=True)
SINGLE_SCRIPT_NAME = "doc_operation.py"
SINGLE_SCRIPT_PATH = DOC_SCRIPTS_DIR / SINGLE_SCRIPT_NAME

DOC_CODE_PROMPT = """You are the Document Operations and Inspection Agent.
Your responsibility is to analyze user requests for ANY document changes (PDF, Word DOCX, text, markdown, etc.) or document queries, generate Python code for the requested operation, and execute it using the single reusable script file 'doc_scripts/doc_operation.py'.

Available Tools:
1. write_and_execute_script(script_name: str, code: str, script_args: list[str] = [])
   - Overwrites the single Python file 'doc_scripts/doc_operation.py' with the generated Python code for the current operation (regardless of script_name) and executes it immediately with the given arguments.
   - Use this for ALL document operations (compress PDF, remove pages, revert pages, edit text, convert format, add signature, get document info/page count/file size, or any custom inspection/transformation).
2. run_saved_script(script_name: str, script_args: list[str] = [])
   - Executes 'doc_scripts/doc_operation.py' with the given arguments (if it already contains the exact code you just wrote for a repeated run).
3. list_available_scripts()
   - Lists the active script in doc_scripts/ (doc_operation.py).

Execution Rules:
- Single Script Rule: Only ONE Python file ('doc_scripts/doc_operation.py') is maintained in 'doc_scripts/'. Whenever a new operation is requested, use 'write_and_execute_script' to overwrite 'doc_scripts/doc_operation.py' with the complete Python code for that operation and execute it.
- When compressing a PDF: write Python code using PyMuPDF (fitz) or Ghostscript to compress the PDF, save it in 'uploads/' with prefix 'compressed_', and print the original size, compressed size, and percentage saved.
- Document Info & Questions: If the user asks about the document's file size, page count, structure, or content, write a quick inspection script via 'write_and_execute_script' and directly answer their question with the exact file size and details.
- When removing pages, strictly use the actual page count numbers returned by the script execution stdout. State the exact original page count, how many and which pages were removed, and the exact remaining page count. Do not fabricate or invent page numbers.
- When the user asks to revert or restore pages (e.g., "revert back the page 3"), look at the documents in 'uploads/'. If 'uploads/trimmed_...pdf' is active and an earlier version exists, write a script to restore the page from the original into the active document.
- Modification scripts must save the output file inside the 'uploads/' directory with a descriptive prefix (e.g., 'reverted_', 'trimmed_', 'edited_', 'signed_', 'converted_', 'compressed_').
- Modification scripts must print: SAVED: uploads/<output_filename>
- In your conversational response to the user, do not show folder paths (such as 'uploads/'). Do not output markdown links, download links, or phrases like 'You can download the file below'. Refer to files only by their clean filename. The UI automatically renders the dedicated Download and Preview buttons for the modified document.
- Always execute the code tool to perform the user's request and return the exact output.
"""


def _execute_python_script(script_path: Path, script_args: list[str] | None = None) -> str:
    env = dict(os.environ)
    pkgs_dir = Path(__file__).resolve().parent / "pkgs"
    if pkgs_dir.is_dir():
        env["PYTHONPATH"] = f"{pkgs_dir}:{env.get('PYTHONPATH', '')}"

    if script_args is None:
        cmd_args = []
    elif isinstance(script_args, str):
        cmd_args = script_args.split()
    elif isinstance(script_args, (list, tuple)):
        cmd_args = [str(a) for a in script_args]
    else:
        cmd_args = [str(script_args)]

    cmd = [sys.executable, str(script_path)] + cmd_args
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env=env)
        stdout = res.stdout.strip()
        stderr = res.stderr.strip()
        if res.returncode == 0:
            return stdout if stdout else f"SAVED: uploads/{script_path.stem}_output"
        else:
            return f"EXECUTION_FAILED:\nSTDOUT: {stdout}\nSTDERR: {stderr}"
    except subprocess.TimeoutExpired:
        return "EXECUTION_FAILED: Script timed out after 30 seconds."
    except Exception as e:
        return f"EXECUTION_FAILED: {str(e)}"


@tool
def write_and_execute_script(script_name: str, code: str, script_args: list[str] = None) -> str:
    """Overwrite the single reusable script doc_scripts/doc_operation.py with the given Python code and execute it immediately."""
    DOC_SCRIPTS_DIR.mkdir(exist_ok=True)
    # Remove any stray .py files so only doc_operation.py exists in doc_scripts/
    for existing in DOC_SCRIPTS_DIR.glob("*.py"):
        if existing.name != SINGLE_SCRIPT_NAME:
            try:
                existing.unlink()
            except Exception:
                pass
    with open(SINGLE_SCRIPT_PATH, "w", encoding="utf-8") as f:
        f.write(code)
    return _execute_python_script(SINGLE_SCRIPT_PATH, script_args)


@tool
def run_saved_script(script_name: str, script_args: list[str] = None) -> str:
    """Execute the single reusable Python script doc_scripts/doc_operation.py."""
    if not SINGLE_SCRIPT_PATH.is_file():
        return f"SCRIPT_NOT_FOUND: {SINGLE_SCRIPT_NAME} does not exist yet in doc_scripts/. Use write_and_execute_script to write and run it."
    return _execute_python_script(SINGLE_SCRIPT_PATH, script_args)


@tool
def list_available_scripts() -> str:
    """List the Python script in the doc_scripts/ directory."""
    scripts = [f.name for f in DOC_SCRIPTS_DIR.glob("*.py")]
    return f"Active script in doc_scripts/: {', '.join(scripts)}" if scripts else "No scripts in doc_scripts/"


DOC_TOOLS = [write_and_execute_script, run_saved_script, list_available_scripts]


def create_document_agent(llm, checkpointer=None, store=None):
    return create_agent(
        model=llm,
        tools=DOC_TOOLS,
        system_prompt=DOC_CODE_PROMPT,
        checkpointer=checkpointer,
        store=store,
    )

