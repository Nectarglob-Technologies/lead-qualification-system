// Production settings for infra/main.bicep. Committed to Git: NO secrets and NO personal data
// here (phone numbers, email addresses). Those go into Key Vault (docs/azure_setup.md, step 4).
using 'main.bicep'

param location = 'centralindia'
// Change to 'southindia' if Azure refuses the PostgreSQL size in Central India (SkuNotAvailable)
param postgresLocation = 'southindia'
param postgresSku = 'Standard_B1ms'
param postgresStorageGb = 32
param postgresVersion = '18'
param redisSku = 'Balanced_B0'

// Supplied by the Infrastructure workflow (GitHub environment "production"), never typed here
param postgresAdminPassword = readEnvironmentVariable('PG_ADMIN_PASSWORD', '')
param adminObjectId = readEnvironmentVariable('ADMIN_OBJECT_ID', '')
param appImage = readEnvironmentVariable('APP_IMAGE', '')

// Non-secret app settings. Bicep itself sets APP_ENV, database, Redis, storage, email sign-in
// and the public URL; secrets come from Key Vault. Turning a feature on (AI_PROVIDER=foundry,
// WHATSAPP_ENABLED=true, EMAIL_ENABLED=true) means its Key Vault secrets must exist first.
param appSettings = {
  LOG_LEVEL: 'INFO'
  AGENT_BRAND_NAME: 'Yangpoo'

  AI_PROVIDER:'foundry'
  AZURE_AI_ENDPOINT:'https://retailai-prod-foundry-pj.services.ai.azure.com'
  AI_CHAT_API:'openai'
  AI_CHAT_DEPLOYMENT:'gpt-4.1-mini'
  AI_EMBED_DEPLOYMENT:'text-embedding-3-small'

  CRM_PROVIDER: 'none'
  CRM_WRITE_BACK_ENABLED: 'false'

  // Live sending stays off until it is approved (phase F)
  WHATSAPP_ENABLED: 'true'
  WHATSAPP_LIVE_SEND_ENABLED: 'true'
  WHATSAPP_RECIPIENTS: 'test'
  WHATSAPP_PHONE_NUMBER_ID: '1528325560357881'
  WHATSAPP_BUSINESS_ACCOUNT_ID: '1697822438615994'
  WHATSAPP_DISPLAY_NUMBER: '+919324837450'

  EMAIL_ENABLED: 'true'
  EMAIL_LIVE_SEND_ENABLED: 'true'
  EMAIL_RECIPIENTS: 'test'
  EMAIL_FROM_NAME: 'Yangpoo Admissions'
  EMAIL_READ_FOLDER: 'LQA'
  EMAIL_SUBJECT_TAG: 'Yangpoo'
}
