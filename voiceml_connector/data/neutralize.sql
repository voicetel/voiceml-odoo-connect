-- A neutralized copy of the database must not act on the provider's account
-- or send recordings to the model. Without the API key every REST call is
-- refused before it is made, and no webhook signature verifies; without the
-- signing key no browser registers.
UPDATE res_company
   SET voiceml_api_key = NULL,
       voiceml_signing_key_secret = NULL,
       voiceml_llm_key = NULL,
       voiceml_phone_enabled = false,
       voiceml_analyze_calls = false,
       voiceml_fetch_prices = false,
       voiceml_sip_sync = 'off';
