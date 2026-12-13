# A Predictions question is curved across the Offering, with an AUC cutoff

The published formula scores each student 25 + 5 × (AUC − average) / (best − average), between 15 and 30, less 2 for a Format penalty. The 26FS BANA 4080 competition showed two problems with curving each Course on its own. The AUCs bunched tightly: 84 of 109 fell between 0.83 and 0.84, and the gap between the average and the best was about 0.01. So a student 0.02–0.03 below the average, with a model well above the Part 2 baseline, scored 15 to 19. And a Course's outliers moved everyone else in it: two low AUCs in section 002 pulled its average down, so the same AUC scored about 5 points higher in 002 than in 001.

Brad decided (2026-12-13) on two changes:

- **One curve for the Offering.** The average and best come from every student with an AUC in every Course of the Offering, so the same AUC earns the same points in every section. `canvas curve` takes an Offering name for this, as `canvas matches` does, and still curves a single Course when given one.
- **A cutoff.** An AUC at or above the cutoff (0.80 for the BANA 4080 Final Project) scores at least the base, 25. Above the average the formula is unchanged, so a better model still earns more. Below the cutoff the formula and the floor of 15 still apply.

The Format penalty comes off after the cutoff, so a penalized file at the cutoff's 25 gets 23. The cutoff's value is the competition's, so it goes in the Grading guide (ADR 0003), and `canvas curve --cutoff` defaults to none.

Every score is the same as or higher than the published formula would give. The change trades fine distinctions below the average, where everyone from the cutoff up to the average gets 25, for grades that don't hinge on a few thousandths of AUC.

## Considered Options

- **Curve each Course on its own (the published formula, as the project write-up says)**: rejected for the reasons above.
- **Use the median instead of the mean**: rejected. It resists outliers, but here the median sat above the mean, which shrank the gap between the center and the best AUC and lowered the scores at the bottom further.
- **Leave outliers out of the average**: rejected. It needs a rule for what counts as an outlier, and it still leaves the tight spread punishing reasonable models.
- **Take the Format penalty off before the cutoff, so nobody at or above it drops below 25**: rejected. It would make the penalty free for anyone between the cutoff and the average.
