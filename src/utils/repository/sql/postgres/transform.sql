-- Raw JSON -> typed rows for one run. Rerunnable: it replaces that run's rows.
DELETE FROM analytics.awards WHERE run_id = %(run_id)s;
DELETE FROM analytics.transactions WHERE run_id = %(run_id)s;

-- Columns named: ALTER TABLE adds new ones at the end, so position alone would drift
INSERT INTO analytics.awards (
    run_id, award_id, piid, recipient_name, recipient_uei, awarding_office, naics_code,
    psc_code, date_signed, total_obligation, base_and_all_options, number_of_offers,
    extent_competed, set_aside, pricing_type,
    description, solicitation_number, period_start, period_end
)
SELECT run_id,
       award_id,
       detail ->> 'piid',
       detail -> 'recipient' ->> 'recipient_name',
       detail -> 'recipient' ->> 'recipient_uei',
       detail -> 'awarding_agency' ->> 'office_agency_name',
       detail -> 'latest_transaction_contract_data' ->> 'naics',
       detail -> 'latest_transaction_contract_data' ->> 'product_or_service_code',
       (detail ->> 'date_signed')::date,
       (detail ->> 'total_obligation')::numeric,
       (detail ->> 'base_and_all_options')::numeric,
       (detail -> 'latest_transaction_contract_data' ->> 'number_of_offers_received')::integer,
       detail -> 'latest_transaction_contract_data' ->> 'extent_competed_description',
       detail -> 'latest_transaction_contract_data' ->> 'type_set_aside_description',
       detail -> 'latest_transaction_contract_data' ->> 'type_of_contract_pricing_description',
       detail ->> 'description',
       nullif(detail -> 'latest_transaction_contract_data' ->> 'solicitation_identifier', ''),
       (detail -> 'period_of_performance' ->> 'start_date')::date,
       (detail -> 'period_of_performance' ->> 'end_date')::date
FROM raw.awards
WHERE run_id = %(run_id)s;

-- jsonb_array_elements turns one JSON list into one row per element
INSERT INTO analytics.transactions
SELECT r.run_id,
       r.award_id,
       t ->> 'id',
       t ->> 'modification_number',
       (t ->> 'action_date')::date,
       t ->> 'action_type_description',
       (t ->> 'federal_action_obligation')::numeric
FROM raw.awards r
CROSS JOIN LATERAL jsonb_array_elements(r.transactions) AS t
WHERE r.run_id = %(run_id)s
ON CONFLICT (run_id, transaction_id) DO NOTHING;
