# PackTwin

PackTwin is a Python prototype for Tata Grad Round 2 that compares three battery pack designs for a 48 V delivery scooter.

| Design | Configuration | Cells |
| --- | --- | --- |
| Baseline | 13S8P | Samsung INR21700-50E |
| Samsung branch | 13S9P | Samsung INR21700-50E |
| LFP branch | 15S7P | Keeppower IFR32700 LFP |

## Verify the Samsung 50E data

Place these three archives in `data/raw/`.

- [TP_k01_01.zip](https://ndownloader.figshare.com/files/47627050)
- [TP_k01_02.zip](https://ndownloader.figshare.com/files/47627056)
- [TP_k01_03.zip](https://ndownloader.figshare.com/files/47627068)

Run from the project root with Python 3. The verifier uses only the standard library.

```sh
python scripts/verify_samsung_50e.py
```

The verifier reads the initial 23 °C and 45 °C check-up CSVs directly from the ZIPs. It prints the detected delimiter, headers, measurement row count, and presence of each required column. Nominal temperatures come from the filenames. The chamber-temperature column is present in all six published check-ups and contains zero populated readings. The verifier reports that count separately. Missing or unreadable inputs and missing columns produce a nonzero exit status. The archives and measurements are opened read-only.

## Extract the 50% SOC HPPC discharge pulses

Run with Python 3.10 or newer from the project root. The extractor uses the standard library and reads the six check-ups from the archives in `data/raw/`.

```sh
python -m scripts.extract_hppc_50soc
```

The command regenerates two files in `data/processed/`.

- `hppc_50soc_samples.csv` contains one row per original sample from each complete discharge/recovery pair. It includes `cell_id`, `nominal_ambient_c`, `split`, `pulse_id`, `phase`, `elapsed_s`, and the original measurement fields and step code. The filename supplies `nominal_ambient_c`. Empty or `NaN` chamber readings become empty `amb_temp` cells. `TP_k01_01` and `TP_k01_02` are `train` and `TP_k01_03` is `held_out` at both temperatures.
- `hppc_50soc_summary.csv` contains one row per expected pair with both step codes, the median and minimum recorded pulse currents, phase durations, sample counts, and a status and issue. Durations run from the first sample of each phase to the first sample of the next recorded step. Phase duration and sample count checks use the observed 30–31 s and 1,503 samples per phase for this set of recordings. Missing, incomplete, ambiguous, or unreadable inputs produce a nonzero exit status and a diagnostic in the summary. The sample file contains only complete pairs.

Tables 2 and 6 describe three 50% SOC discharge/recovery pairs with 30-second steps and current magnitudes of 1/3 C, 2/3 C, and 1 C. All six files record the same sequence:

```text
5012 → 5014 → 0 → 5011 → 5013 → 0
5022 → 5024 → 0 → 5021 → 5023 → 0
5032 → 5034 → 0 → 5031 → 5033 → 0
```

The first two codes on each line are the discharge and its immediate recovery. The third and sixth codes are unlabeled in the protocol and appear as `0` in the files, covering SOC reset and pause. Codes ending in `1` and `3` mark the corresponding charge and its recovery. Recorded discharge current is negative, and the immediate recovery is at 0 A. Steady discharge currents match the three targets. The first discharge in every file briefly reaches about −4.9 A on its way to the approximately −1.63 A plateau. [Stroebl et al., HPPC protocol and step-code tables](https://pmc.ncbi.nlm.nih.gov/articles/PMC11412976/)

`elapsed_s` is relative to the first discharge-coded sample, which reads 0 A in these recordings. The source `run_time` is an elapsed timestamp with unbounded hours. The extractor retains the original spacing, including the roughly 0.23 s gap after the first discharge sample and the roughly 20 ms spacing through most of each phase.

### Pre-pulse resting voltage

The pulse summary also records a reference voltage from the immediately preceding step `0` in the raw ZIP. The extractor takes the median of at least three voltage samples recorded 0.100–30.000 s before the first discharge-coded row. The lookback must have strictly ordered timestamps and a current magnitude of at most 0.010 A. The 100 ms guard excludes the voltage transition that appears in the last 1–4 ms before the step code switches, while the recorded current is still zero. The summary includes the number of samples, first and last raw timestamps, most recent measured voltage, and maximum absolute current among the selected samples. If a reference is unavailable, the summary flags the reason, the pulse samples remain available, and the voltage fit and evaluation omit that pulse.

## Fit and evaluate the cell-voltage model

Run from the project root in PowerShell. These commands were tested with Python 3.14.3.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt --disable-pip-version-check --retries 1 --timeout 15
.\.venv\Scripts\python.exe -m scripts.extract_hppc_50soc
.\.venv\Scripts\python.exe -m scripts.fit_hppc_voltage
```

The first-order Thévenin model uses the measured resting voltage `V_ref` as a fixed reference through each short pulse and recovery. It approximates the underlying open-circuit voltage as constant over that window and initializes polarization to zero after the pre-pulse rest. With discharge current `I` negative, the prediction is `V = V_ref + R0·I + V_p`, where `dV_p/dt = (R1·I − V_p)/tau`. The exact exponential update holds the previous measured current over each original timestamp interval. The ohmic term uses the instantaneous measured current, including the onset spike. [Thévenin model equations](https://thevenin.readthedocs.io/stable/user_guide/model_description.html)

At each nominal chamber setpoint, ordinary least squares gives one shared set of parameters from both training cells and all three pulse levels, including all discharge and recovery samples. Both resistances are bounded below by 0.001 mΩ and `tau` by 0.001 s. The comparison model fits one positive series resistance with the same training samples and reference rule. Both fits are frozen before reading the held-out voltage traces. Predictions for `TP_k01_03` use its own pre-pulse references, currents, and timestamps. Phase RMSE pools the original samples within each nominal temperature and phase. Worst-error rows give the pulse ID, source timestamp, elapsed time, current, measured voltage, predicted voltage, and signed prediction error.

The model command regenerates these files in `data/processed/`.

- `hppc_voltage_parameters.csv` records the fitted resistances, time constants, and training counts.
- `hppc_voltage_pulse_metrics.csv` records discharge and recovery errors for each pulse and model.
- `hppc_voltage_held_out_metrics.csv` pools held-out discharge and recovery errors by nominal temperature and model.
- `hppc_voltage_held_out.png` shows the first held-out pulse and recovery at each nominal temperature, with an onset detail.

This is a cell-voltage check at 50% SOC on three Samsung INR21700-50E cells. The temperatures are nominal chamber setpoints.

## Compare the Round 1 packs

Run from the project root using the environment above. The fit command refreshes the training reference and current range alongside the existing RC parameters. The comparison command runs both fitted temperatures by default. Add `--temperature 23` or `--temperature 45` to export one setpoint.

```powershell
.\.venv\Scripts\python.exe -m scripts.fit_hppc_voltage
.\.venv\Scripts\python.exe -m scripts.pack_comparison
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

`scripts.pack_comparison` exposes `compare_designs()` for the design table, `compare_current_sharing("B0", 45)` for aligned matched and stress results, and `check_lfp_charger()` for the B2 voltage comparison. `load_samsung_fit(45)` and `simulate_samsung_pack("B0", fit, stress=True)` give callers the individual cell currents as a series-group by parallel-cell array at each timestamp. The command writes two files.

- `data/processed/pack_design_summary.csv` has the Round 1 inputs and sources, nominal and estimated usable energy, cell-only mass, margin to 1,800 Wh, and the B2 charger comparison.
- `data/processed/pack_current_sharing.csv` has an aligned row per design, nominal temperature, and timestamp, with matched and stress voltage and current, stress-minus-matched deltas, current-balance residual, and current extrapolation flags.

### Design estimates and charger voltage

The presets follow the Round 1 submission, *PotatoChips_TELIPORT_CS2_v3.pdf*, p. 2. The Samsung designs use 3.63 V, 4.9 Ah, 69.5 g maximum per cell, and an assumed 90% usable depth of discharge. B2 uses 3.2 V, 6.0 Ah, approximately 141 g per cell, and an assumed 95% usable depth of discharge. The nominal energy estimate is `S × P × cell V × cell Ah`. Estimated usable energy multiplies that value by the assumed depth of discharge. The margin subtracts 1,800 Wh from that estimate. Mass covers cells only. These are separate arithmetic estimates from the short-pulse voltage predictions. [Samsung SDI cell specification](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/196/INR21700_2D00_50E-Cell-Specification_5F00_V1.0_5F00_180711.pdf) · [Keeppower product specifications](https://www.keeppower.com.cn/products_detail.php?id=836)

The 15S LFP design needs 54.75 V to reach the stated 3.65 V per-cell full-charge target. The illustrative 54.6 V charger is 0.15 V below that target. This compares setpoint voltages only. Reaching the full-charge target and validating a charger, BMS, and pack combination require different checks. [Keeppower charging specifications](https://www.keeppower.com.cn/products_detail.php?id=836)

### Samsung voltage predictions and synthetic current sharing

Both Samsung designs start rested at 50% SOC and run 5 s of rest, 20 A for 20 s, 40 A for 5 s, and 30 s of recovery with a default 0.05 s step. The model holds the median measured **training** rest voltage fixed at the selected nominal setpoint. SOC is tracked by coulomb counting with unity efficiency. Average SOC falls by less than 0.5 percentage points during the load. The solver assumes ideal pack connections and excludes controller cutoffs, protection events, and thermal feedback. The predictions use cell-level evidence near 50% SOC. The LFP branch has its own specifications and charger calculation.

In each series group the solver sums the parallel branch currents to the requested pack current and solves the common terminal voltage. The shared RC update advances each branch with its own current from the previous step. The output uses positive current for discharge, including negative branch values if current circulates within the stressed group during recovery. The stress case lowers only the first cell's R0 in the first group by 20%. It is a synthetic sensitivity case. A flag marks any cell-current magnitude above the largest observed current magnitude used in that temperature's fit (about 4.902 A at both setpoints). This flag describes the fit range.

## Launch the local dashboard

From the project root in PowerShell, install the Python requirements if needed, then launch Streamlit.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open `http://127.0.0.1:8501`. **Compare designs** shows the three estimates and the B2 charger check. **Current sharing** calls the same pack engine as the CLI with the selected Samsung design, nominal setpoint, and mismatch setting. **Model evidence** reads the generated held-out figure and metrics. If the fitted outputs in `data/processed/` are missing, run the extraction and fit commands above.

Run the engine and Streamlit AppTest checks with `.\.venv\Scripts\python.exe -m unittest discover -s tests`.

### Inspect current sharing in 3D

In **Current sharing**, choose **Pack layout** to see all 13 groups or **Inspect parallel group** to see the selected group's cells. Group 1 contains the synthetic lower-R0 cell when mismatch is enabled. A1 adds position 9 to each group. Gold identifies those added cells and a magenta ring marks the lower-R0 cell. The geometry is conceptual and the placement and enclosure remain unverified.

**Jump to 40 A peak** selects the earliest solver frame with the highest individual current in the 40 A segment. The time slider selects other frames from the same load profile. Both charts mark the selected time. In the close-up, the color scale and cell hover use the individual solver currents from that frame. At 45 °C in A1, group 1 averages 4.44 A at the peak frame. The lower-R0 cell reaches 5.23 A with mismatch enabled. All nine cells show 4.44 A in the matched case. The Plotly view uses a browser with WebGL support.

Beside the close-up, **BMS sensor view** shows the simulated readings from one pack-current sensor and one voltage reading per series group. **PackTwin cell estimates** shows the selected group's average and highest branch current and the highest-current position. The panel takes the group voltage directly from the parallel-branch solver. In stress mode, the peak-current delta compares the same group, load, and frame in the matched run. The 4.902 A training boundary describes the electrical model's fit range. This illustrative sensing setup specifies no BMS protection thresholds.

### Demo the design history

1. Open **Design history** and select **B0 · Baseline (13S8P)**. A1 and B2 are also seeded and link back to B0.
2. Under **Create a branch**, enter a name such as `Courier 9P`, select **9P**, choose a nominal setpoint and matched or lower-R0 cells, and select **Save branch**. The app opens the new version.
3. Refresh the page or restart Streamlit. Use **Open a saved version** to reopen `Courier 9P`. Reopen B0 to see its original 8P design and scenario.
4. In **Compare with parent**, look for **+208.1 Wh** in both estimated usable energy and target margin, and **+0.90 kg** in cell-only mass. Any saved temperature or mismatch changes appear under **Saved scenario differences**. The comparison uses a single nominal setpoint, the fixed illustrative load profile, and a single mismatch setting for both simulations. Its controls start from the saved version's settings. Changes to those controls leave the history intact.
5. Open **How these results were calculated** for the design arithmetic, the source of the measured cell evidence, and the limits of the simulated current result.

User-created snapshots live in `data/processed/design_history.json`. The JSON stores the parent link, selected design inputs and scenario settings, and sources and assumptions. The local history is excluded from Git. Saving appends a new snapshot. Branch editing supports the Samsung 13S8P and 13S9P configurations, the two fitted setpoints, and the existing mismatch switch. The LFP preset supports the design-estimate comparison. Reopened comparisons use the current fitted model files.

## Reproduce the charging assessment

With the three raw ZIPs in `data/raw/`, run from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m scripts.extract_samsung_charging
.\.venv\Scripts\python.exe -m scripts.charging --charger-current 16
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

The extractor writes `data/processed/samsung_charge_samples.csv` and `data/processed/samsung_charge_summary.csv`. It reads the six ET files directly from the ZIPs and preserves the original step-21 readings and timestamps. Durations span the first to last recorded samples. Charge in Ah is the trapezoidal integral of signed current over the recorded intervals. The reported CC level is the median from 10 s onward while voltage is 3.20–4.15 V, excluding 4.15 V and above. The 23 °C and 45 °C labels are nominal chamber setpoints.

Stroebl Table 1 places the section-A charge after preliminary 1C CC–CV discharge and a 25 min rest. The same `0` code covers both preceding steps in these files. The extractor verifies a discharge ending near 2.50 V at the C/20 magnitude followed by a near-zero-current rest before step `21`. Table 6 specifies C/2 charge to 4.20 V and a C/20 cutoff, equivalent to about 2.45 A and 0.245 A. Four traces contain a brief negative onset sample and a brief above-plateau excursion near the CV transition. Those measurements remain in the exported traces. Missing, ambiguous, or incomplete segments are flagged in the summary and cause a nonzero extractor exit. [Stroebl et al., Tables 1 and 6](https://doi.org/10.1038/s41597-024-03859-z)

In **Charging**, select a nominal setpoint to view the measured cell curves and change the shared illustrative charger current. The pack lower bound assumes delivery of nominal Ah and divides it by the lower of the selected charger ceiling and the Samsung SDI maximum cell charge current of 4.9 A times the parallel count. This uses the maximum in §3.8. The measured traces use the study's lower CC setting and include measured taper. Taper can increase actual pack charging time. B2 retains its full-charge setpoint comparison and has no duration estimate. [Samsung SDI cell specification](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/196/INR21700_2D00_50E-Cell-Specification_5F00_V1.0_5F00_180711.pdf)

**Design history** uses the same live charger setting for both Samsung versions. At the illustrative default of 16 A, B0's 39.2 Ah gives a 2.45 h minimum and the target remains unconfirmed. A1's 44.1 Ah gives about 2.76 h, which rules out the 2.5 h target under these assumptions. The charger setting is a shared comparison input. Saved design snapshots keep their existing discharge scenario settings.

## Reproduce the thermal screen

From the project root, with the Samsung voltage fit already generated, run these commands in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m scripts.thermal --temperature 45 --initial-cell-c 45 --resistance-k-per-w 12 --heat-capacity-j-per-k 65 --stress
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

The thermal command writes `data/processed/thermal_summary.csv` and `data/processed/thermal_cell_traces.csv`. The **Thermal** tab uses the same calculation and lets you change the matched/stress setting, select the nominal fit and assumed ambient together, and set the per-cell thermal resistance, heat capacity, and starting temperature. Both packs use the same inputs and the existing 60 s load. The displayed peers are the other cells in group 1, which have identical inputs in this scenario. The solver calculates the extrema across every modeled cell.

The electrical solver provides each cell's current and its actual RC polarization voltage. Its internal current and polarization voltage are signed negative during discharge. The exported cell current uses positive values for discharge. Squaring either sign gives the same irreversible heat. The stress case changes one cell's R0 by 20%, and its heat calculation uses that cell's reduced resistance. The fitted values are converted from mΩ to Ω by dividing by 1,000. The equations use current in A and polarization voltage in V.

```text
q_ohmic [W] = I_cell [A]^2 × R0 [Ω]
q_polarization [W] = Vpol [V]^2 / R1 [Ω]
q_irr [W] = q_ohmic + q_polarization
Cth [J/K] × dT_cell/dt [K/s] = q_irr [W] − (T_cell − T_ambient) [K] / Rth [K/W]
T_eq = T_ambient + Rth × q_irr
T_next = T_cell + (T_eq − T_cell) × (1 − exp(−dt / (Rth × Cth)))
```

The thermal update holds the interval-start heat constant over each electrical time step. Temperature differences in kelvin and degrees Celsius have the same magnitude. The illustrative defaults are 12 K/W, 65 J/K, and a 45 °C starting cell temperature at 45 °C ambient. The electrical RC state can still dissipate heat in recovery. This calculation includes the two electrical resistors only. Reversible entropic heat and heat from interconnects are outside the calculation, and temperature does not feed back into the fitted electrical parameters.

Forgez et al. measured internal and surface temperatures on a cylindrical LFP/graphite cell and identified separate internal and external heat-transfer resistances. PackTwin uses one temperature state per Samsung cell and an assumed cell-to-ambient resistance. The thermal constants are illustrative, with no calibration to those experiments or to the Stroebl charge traces. Chamber-temperature readings stay missing where the source did not record them. [Forgez et al., *Journal of Power Sources*, 2010](https://doi.org/10.1016/j.jpowsour.2009.10.105)

The dashboard carries over the cell-current extrapolation flags from the electrical fit. **Pack thermal target unverified** is the status of the 55 °C target at 45 °C ambient. A below-target result describes only the selected short load and assumptions. Pack assessment still needs enclosure heat-transfer data, cell-to-cell thermal coupling, and a representative delivery duty cycle. B2 (LFP) thermal results are unestimated.

## Dataset citation

Stroebl, F., et al. (2024). *Multi-Stage Lithium Ion Battery Aging Study*. Figshare. [Dataset DOI 10.6084/m9.figshare.25975315](https://doi.org/10.6084/m9.figshare.25975315)
