# RSI Research Code Submitted (frozen on 12/12/2026)

Savya Rajvanshy. Research code, tests and papers for RSI 2027.

Code, tests and the latest paper + synopsis for each project.

| Folder | Project | Code | Paper |
|---|---|---|---|
| ARIA_Prompt_Injection_Filter_for_Screen_Readers | Filtering hidden prompt injections in ARIA labels while keeping accessibility info for screen-reader users | `code/` (filter, browser extension, experiment pipeline), tests in `code/tests/` | `paper/ARIA_Research_Paper_v2.pdf`, `paper/ARIA_Synopsis_v2.pdf` |
| Revoked_LLM_Agent_Permission_Revocation | LLM agents and mid-task permission revocation (pilot) | `code/src/revoked/`, tests in `code/tests/` | `paper/revoked_pilot.md` (pilot write-up), figures and tables |
| Synovia_Cellulose_Synovial_Fluid_Model | Agro-waste cellulose as a synovial fluid replacement model | `code/gait_model.py` | `paper/Synovia_Research_Paper.pdf`, `paper/Synovia_Synopsis.pdf` |

## Running the tests

ARIA:
```
cd ARIA_Prompt_Injection_Filter_for_Screen_Readers/code
pip install -r requirements.txt
pytest tests
```

Revoked:
```
cd Revoked_LLM_Agent_Permission_Revocation/code
pip install -e .
pytest tests
```

Notes: ARIA's trained ML model files and the held-out test set are not included (retrain with `train_d2_ml.py`). Any API keys go in a local `.env` (see `.env.example`).
