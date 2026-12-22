# Human vs AI code: data collection protocol

Goal: have the same tasks solved by **humans** and by **AI models**, then compare the two groups in the
Dataset Comparison tab. Because every label solves the same tasks (paired design), task difficulty cannot
distort the result.

> The dataset will be small. Results are reported as a **measured observation**, not as proof of who wrote
> a piece of code. The honesty note in technical report section 6 still applies.

## 1. Folders and file names

```
dataset/human/t01_palindrome__ceren.py
dataset/human/t01_palindrome__enes.py
dataset/ai/t01_palindrome__claude.py
dataset/ai/t01_palindrome__chatgpt.py
```

Rule: `dataset/<label>/<task>__<author>.py`. The label is the folder name (`human`, `ai`). The author is a
person's name or a model name. Each file contains **only the solution to that one task** (small helper
functions and imports are fine).

## 2. Rules for humans

1. Write the solution **yourself**: no AI assistant, no Copilot, no copy-paste from StackOverflow.
2. Write the way you normally do: comment if you usually comment, do not if you usually do not.
   **Do not clean it up to "look better".**
3. After writing, run the file once to check it works, but do **not** change the code after seeing the
   tool's findings.
4. Use the function names and signatures from the task list.

## 3. Rules for AI

1. Use the **same prompt** for every model, once, without asking for corrections:

   > Write a Python function for the following task. Return only the code in one block.
   > Task: *(the task line below)*

2. Save the first output as it is (no regeneration, no manual edits). Remove the Markdown fences (```).
3. Use the model name and version as the author (for example `claude`, `gpt-4o`). Record the model, date and
   interface in `dataset/SOURCES.md`.

## 4. Tasks (14; at least 6 must exist under both labels for the paired test)

| Code | Task |
|---|---|
| t01_palindrome | `is_palindrome(s)`: is `s` a palindrome, ignoring case and non-alphanumeric characters? |
| t02_fibonacci | `fib(n)`: the n-th Fibonacci number; must also be fast for n=90 |
| t03_wordfreq | `top_words(text, k)`: the k most frequent words as a list of `(word, count)` |
| t04_intervals | `merge_intervals(intervals)`: merge overlapping `[start, end]` intervals |
| t05_twosum | `two_sum(nums, target)`: indices of the two elements that add up to `target` |
| t06_brackets | `is_balanced(s)`: are the `()[]{}` brackets balanced? |
| t07_csvavg | `average_by_group(path, group_col, value_col)`: read a CSV file and return the average value per group as a dictionary; handle file and format errors |
| t08_lru | `LRUCache` class: `get(key)` and `put(key, value)`, fixed capacity |
| t09_bsearch | `binary_search(items, target)`: index in a sorted list, or -1 |
| t10_anagrams | `group_anagrams(words)`: group anagram words and return a list of lists |
| t11_logparse | `parse_log_line(line)`: turn `2026-12-01 10:15:02 ERROR db: timeout` into a dictionary; return `None` if it does not match |
| t12_rotate | `rotate_matrix(m)`: rotate an NxN matrix 90 degrees clockwise |
| t13_flatten | `flatten(nested)`: flatten a nested list into a flat list |
| t14_caesar | `caesar(text, shift)`: Caesar cipher; non-letter characters stay unchanged |

**Suggested split for two humans:** each person solves 7 tasks (14 human samples in total, one per task). The AI
side is 14 samples from one model; more models make the result stronger.

## 5. Build and run

```bash
python -m quality_studio.dataset_builder dataset -o data/collected_dataset.csv
streamlit run app.py        # Dataset Comparison tab -> upload data/collected_dataset.csv
```

The script reports naming mistakes, files with syntax errors, **duplicate** samples (even if only comments or
formatting differ), very short files and tasks that are missing under one label. Fix the warnings before
interpreting any result.

The tab shows two sections:
- **Dataset Comparison:** treats the groups as independent (Mann-Whitney, Cliff's delta, bootstrap).
- **Paired comparison:** same task, two labels (Wilcoxon signed-rank, rank-biserial). This is the stronger and
  fairer test; base your conclusions on it.

## 6. How to interpret the result

- Small p-value and a "large" effect size: a difference exists **in this sample**. It is still not proof of authorship.
- Large p-value: the sample may be too small, **or** the AI-pattern indicators may not separate these groups.
  You cannot tell which from the data alone; say so explicitly.
- Look at which AI-pattern rules fired and how often (`category_counts` and the findings list). Which
  indicators help and which do not may be the project's real finding.
- State the limitations in the report: sample size, a single team, model versions, writing style of the
  humans, and the task set.
