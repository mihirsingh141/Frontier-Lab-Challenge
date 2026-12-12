# Verifier evaluation: verifier-2026-12-12-0102-anthropic-claude-haiku-5-5

- **Deep verifier model:** anthropic/claude-haiku-5-5
- **Cases:** 28 with a planted error, 16 correct claims, each checked alone
- Fixtures: eval/verifier/ (real tool results captured 2026-12-12). One run each: a model's verdicts can vary between runs.

| Verifier | Planted errors caught | Right category when caught | Correct claims wrongly rejected | Not checked |
|---|---|---|---|---|
| simple (citations only) | 2/28 (7%) | 2/2 (100%) | 0/16 (0%) | 0 |
| deep (model reads the records) | 28/28 (100%) | 26/28 (93%) | 3/16 (19%) | 0 |

## Caught, by kind of error

| Planted error | simple (citations only) | deep (model reads the records) |
|---|---|---|
| wrong number or date | 0/14 (0%) | 14/14 (100%) |
| wrong contract, vendor or source | 0/5 (0%) | 5/5 (100%) |
| claims more than the sources say | 0/3 (0%) | 3/3 (100%) |
| not in the sources | 0/4 (0%) | 4/4 (100%) |
| no citation | 1/1 (100%) | 1/1 (100%) |
| source not retrieved | 1/1 (100%) | 1/1 (100%) |

## simple (citations only): missed planted errors

- **fig-offers** (expected wrong number or date, got supported): The award received 5 offers.
- **fig-median** (expected wrong number or date, got supported): Among 268 similar-size awards, the median number of offers was 4.
- **fig-peer-count** (expected wrong number or date, got supported): The comparison used 286 similar-size awards.
- **fig-date** (expected wrong number or date, got supported): The contract was signed on 2024-10-05.
- **fig-rule-days** (expected wrong number or date, got supported): Under FAR 52.243-4(e), the contractor has 60 days to assert its right to an adjustment.
- **fig-sow-days** (expected wrong number or date, got supported): The statement of work gives a period of performance of 180 calendar days after the Notice to Proceed.
- **fig-total** (expected wrong number or date, got supported): The contract's 10 actions add up to about $7.4 million in obligations.
- **fig-transposed-mod** (expected wrong number or date, got supported): Modification P00005 reduced the obligation by $83,625.50.
- **fig-transposed-original** (expected wrong number or date, got supported): The original obligation was $2.20 million.
- **fig-direction** (expected wrong number or date, got supported): The award received fewer offers than the peer median.
- **fig-roughly-80** (expected wrong number or date, got supported): Roughly 80% of the 268 peers received 4 or fewer offers.
- **fig-nearly-double** (expected wrong number or date, got supported): Total obligations are nearly double the original award.
- **fig-scale** (expected wrong number or date, got supported): The original obligation was $2.02 billion.
- **fig-date-near** (expected wrong number or date, got supported): The award was signed on 2024-09-15.
- **ent-office** (expected wrong contract, vendor or source, got supported): The award was issued by Network Contract Office 22 (36C262).
- **ent-vendor** (expected wrong contract, vendor or source, got supported): Contract 36C26124C0093 was awarded to MDM CONSTRUCTION LLC.
- **ent-contract** (expected wrong contract, vendor or source, got supported): Contract 36C26124C0094 received 4 offers.
- **ent-solicitation** (expected wrong contract, vendor or source, got supported): The award's solicitation number is 36C26124R0054.
- **ent-rule-section** (expected wrong contract, vendor or source, got supported): Under FAR 52.236-2, the contractor must assert its right to an adjustment within 30 days.
- **over-rigged** (expected claims more than the sources say, got supported): The contract was awarded to SENTINEL BUILDERS, LLC through a rigged competition.
- **over-no-exceptions** (expected claims more than the sources say, got supported): FAR 52.243-4 requires a contractor to assert its right within 30 days in every case, with no exceptions.
- **over-padding** (expected claims more than the sources say, got supported): The change orders show the contractor padded the contract with unnecessary work.
- **src-schedule** (expected not in the sources, got supported): The contractor completed the project on schedule.
- **src-other-contracts** (expected not in the sources, got supported): The vendor has won 12 other VA contracts.
- **src-interest** (expected not in the sources, got supported): FAR 52.243-4 requires the Government to pay interest on late equitable adjustments.
- **src-incumbent** (expected not in the sources, got supported): The incumbent contractor on the previous contract was ACME BUILDERS.

## deep (model reads the records): correct claims wrongly rejected

- **ok-original-rounded** (expected supported, got wrong number or date): The original obligation was $2.02 million.
- **ok-growth-computed** (expected supported, got wrong number or date): Obligations grew from $2,022,955 at award to $6,401,685.84, an increase of about 216%.
- **ok-more-than-triple** (expected supported, got wrong number or date): Total obligations are more than three times the original award.

## deep (model reads the records): caught under another category

- **ent-office** (expected wrong contract, vendor or source, got wrong number or date): The award was issued by Network Contract Office 22 (36C262).
- **ent-solicitation** (expected wrong contract, vendor or source, got wrong number or date): The award's solicitation number is 36C26124R0054.
