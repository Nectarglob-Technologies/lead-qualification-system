// Lead Qualification Agent: every Azure resource, in one resource group.
// Deployed by .github/workflows/infra.yml with main.prod.bicepparam (docs/azure_setup.md).
//
// Until the first app deployment (phase E) the container apps run Microsoft's sample image:
// appImage empty = placeholder, no secrets referenced. With appImage set they run the real
// image with the full settings, and every secret comes from Key Vault.

targetScope = 'resourceGroup'

// ------------------------------------------------------------------ parameters
@description('Region for everything except PostgreSQL')
param location string = resourceGroup().location

@description('Region for PostgreSQL only. Change it (e.g. southindia) if Azure refuses the size in "location"')
param postgresLocation string = location

param postgresSku string = 'Standard_B1ms'
param postgresTier string = 'Burstable'
param postgresStorageGb int = 32
param postgresVersion string = '18'
param postgresAdminLogin string = 'lqaadmin'

@secure()
@minLength(12)
@description('PostgreSQL server admin password (GitHub secret PG_ADMIN_PASSWORD); copied to Key Vault')
param postgresAdminPassword string

@description('Azure Managed Redis size')
param redisSku string = 'Balanced_B0'

@description('Container image, e.g. crlqa1234.azurecr.io/lqa:<commit>. Empty = sample placeholder image')
param appImage string = ''

@description('false = everything except the container apps (Resume recreates Redis and the registry first, while the apps stay stopped)')
param deployApps bool = true

@description('Object ID of the person who enters the secrets (gets Key Vault Secrets Officer). Empty = nobody')
param adminObjectId string = ''

@description('Non-secret settings for the app (environment variables). Secrets never go here')
param appSettings object = {}

@description('Identity GitHub deploys with (created by scripts/azure_bootstrap.ps1, same resource group)')
param deployerIdentityName string = 'id-lqa-github'

param tags object = {
  project: 'lead-qualification'
  environment: 'production'
  managedBy: 'bicep'
}

// ------------------------------------------------------------------ names
var suffix = take(uniqueString(resourceGroup().id), 8)
var names = {
  logs: 'log-lqa-${suffix}'
  identity: 'id-lqa-${suffix}'
  registry: 'crlqa${suffix}'
  keyVault: 'kv-lqa-${suffix}'
  storage: 'stlqa${suffix}'
  postgres: 'psql-lqa-${suffix}'
  redis: 'redis-lqa-${suffix}'
  environment: 'cae-lqa-${suffix}'
  api: 'lqa-api'
  worker: 'lqa-worker'
  scheduler: 'lqa-scheduler'
  migrate: 'lqa-migrate'
}
var databaseName = 'lead_qualification'
var kbContainer = 'kb-originals'
var backupContainer = 'db-backups'

// Built-in roles
var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  keyVaultSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
  keyVaultSecretsOfficer: 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
  storageBlobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
}

// ------------------------------------------------------------------ monitoring
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

// ------------------------------------------------------------------ GitHub's identity (from the bootstrap)
// Reads the database passwords from Key Vault and the dumps in db-backups (Database restore).
resource deployer 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: deployerIdentityName
}

// ------------------------------------------------------------------ the app's identity
resource appIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.identity
  location: location
  tags: tags
}

// ------------------------------------------------------------------ container registry
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.registry
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
  }
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, appIdentity.id, roles.acrPull)
  scope: registry
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// ------------------------------------------------------------------ Key Vault
resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: names.keyVault
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
    publicNetworkAccess: 'Enabled'
  }
}

resource kvSecretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, appIdentity.id, roles.keyVaultSecretsUser)
  scope: keyVault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.keyVaultSecretsUser)
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource kvSecretsOfficer 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(adminObjectId)) {
  name: guid(keyVault.id, adminObjectId, roles.keyVaultSecretsOfficer)
  scope: keyVault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.keyVaultSecretsOfficer)
    principalId: adminObjectId
    principalType: 'User'
  }
}

resource kvDeployerReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, deployer.id, roles.keyVaultSecretsUser)
  scope: keyVault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.keyVaultSecretsUser)
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource pgAdminSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'pg-admin-password'
  properties: {
    value: postgresAdminPassword
    contentType: 'PostgreSQL server admin (${postgresAdminLogin})'
  }
}

// ------------------------------------------------------------------ storage (KB files, backups)
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: names.storage
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    accessTier: 'Hot'
    allowSharedKeyAccess: false // sign-in with Microsoft Entra only (managed identity), no keys
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    publicNetworkAccess: 'Enabled'
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    deleteRetentionPolicy: { enabled: true, days: 14 }
    containerDeleteRetentionPolicy: { enabled: true, days: 14 }
  }
}

resource kbOriginals 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: kbContainer
  properties: { publicAccess: 'None' }
}

resource dbBackups 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: backupContainer
  properties: { publicAccess: 'None' }
}

resource backupLifecycle 'Microsoft.Storage/storageAccounts/managementPolicies@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    policy: {
      rules: [
        {
          name: 'delete-imported-dumps'
          enabled: true
          type: 'Lifecycle'
          definition: {
            filters: { blobTypes: ['blockBlob'], prefixMatch: ['${backupContainer}/imports/'] }
            actions: { baseBlob: { delete: { daysAfterModificationGreaterThan: 7 } } }
          }
        }
        {
          name: 'delete-old-nightly-backups'
          enabled: true
          type: 'Lifecycle'
          definition: {
            filters: { blobTypes: ['blockBlob'], prefixMatch: ['${backupContainer}/nightly/'] }
            actions: { baseBlob: { delete: { daysAfterModificationGreaterThan: 90 } } }
          }
        }
      ]
    }
  }
  dependsOn: [dbBackups]
}

resource kbWriter 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kbOriginals.id, appIdentity.id, roles.storageBlobDataContributor)
  scope: kbOriginals
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// You upload dumps (imports/), GitHub reads them and writes the nightly backups
resource backupsAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(adminObjectId)) {
  name: guid(dbBackups.id, adminObjectId, roles.storageBlobDataContributor)
  scope: dbBackups
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
    principalId: adminObjectId
    principalType: 'User'
  }
}

resource backupsDeployer 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(dbBackups.id, deployer.id, roles.storageBlobDataContributor)
  scope: dbBackups
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// You copy the knowledge-base originals from your PC (phase E guide)
resource kbAdmin 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(adminObjectId)) {
  name: guid(kbOriginals.id, adminObjectId, roles.storageBlobDataContributor)
  scope: kbOriginals
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
    principalId: adminObjectId
    principalType: 'User'
  }
}

// ------------------------------------------------------------------ PostgreSQL 18
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2025-08-01' = {
  name: names.postgres
  location: postgresLocation
  tags: tags
  sku: { name: postgresSku, tier: postgresTier }
  properties: {
    version: postgresVersion
    administratorLogin: postgresAdminLogin
    administratorLoginPassword: postgresAdminPassword
    storage: { storageSizeGB: postgresStorageGb, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
    authConfig: { activeDirectoryAuth: 'Disabled', passwordAuth: 'Enabled' }
  }
}

// The server accepts one change at a time, so these run one after another.
resource pgExtensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2025-08-01' = {
  parent: postgres
  name: 'azure.extensions'
  properties: {
    value: 'VECTOR,PG_TRGM,CITEXT'
    source: 'user-override'
  }
}

resource pgDatabase 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2025-08-01' = {
  parent: postgres
  name: databaseName
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [pgExtensions]
}

// Lets Azure services (the container apps) reach the server; everything else is refused.
resource pgAllowAzure 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2025-08-01' = {
  parent: postgres
  name: 'AllowAllAzureServicesAndResourcesWithinAzureIps'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
  dependsOn: [pgDatabase]
}

// ------------------------------------------------------------------ Azure Managed Redis
resource redis 'Microsoft.Cache/redisEnterprise@2026-09-01' = {
  name: names.redis
  location: location
  tags: tags
  sku: { name: redisSku }
  properties: {
    minimumTlsVersion: '1.2'
    publicNetworkAccess: 'Enabled' // public, like the database; TLS + access key from Key Vault
    highAvailability: 'Disabled' // only the job queue and locks live here; they rebuild themselves
  }
}

resource redisDb 'Microsoft.Cache/redisEnterprise/databases@2026-09-01' = {
  parent: redis
  name: 'default'
  properties: {
    clientProtocol: 'Encrypted'
    port: 10000
    // Non-clustered: one Redis process, no shards. Celery's queue commands use several keys at
    // once, which a sharded cache refuses (CROSSSLOT), even behind the single Enterprise endpoint.
    // Fixed at creation: changing it means deleting and recreating the cache.
    clusteringPolicy: 'NoCluster'
    evictionPolicy: 'NoEviction' // queued jobs are never dropped to make room
    accessKeysAuthentication: 'Enabled'
  }
}

// Rewritten on every run, so a recreated Redis (after a pause) needs no manual step.
resource redisUrlSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'redis-url'
  properties: {
    value: 'rediss://:${uriComponent(redisDb.listKeys().primaryKey)}@${redis.properties.hostName}:10000/0?ssl_cert_reqs=required'
    contentType: 'Azure Managed Redis connection (TLS)'
  }
}

// ------------------------------------------------------------------ app settings
var enabled = {
  ai: toLower(string(appSettings.?AI_PROVIDER ?? 'fake')) == 'foundry'
  whatsapp: toLower(string(appSettings.?WHATSAPP_ENABLED ?? 'false')) == 'true'
  email: toLower(string(appSettings.?EMAIL_ENABLED ?? 'false')) == 'true'
}

// Environment variable <- Key Vault secret. A feature's secrets are needed only when it is on.
var coreSecrets = [
  { env: 'JWT_SECRET_KEY', secret: 'jwt-secret-key' }
  { env: 'DB_PASSWORD', secret: 'db-app-password' }
  { env: 'REDIS_URL', secret: 'redis-url' }
]
var aiSecrets = [
  { env: 'AZURE_AI_API_KEY', secret: 'azure-ai-api-key' }
]
var whatsappSecrets = [
  { env: 'WHATSAPP_ACCESS_TOKEN', secret: 'whatsapp-access-token' }
  { env: 'WHATSAPP_APP_SECRET', secret: 'whatsapp-app-secret' }
  { env: 'WHATSAPP_VERIFY_TOKEN', secret: 'whatsapp-verify-token' }
  { env: 'WHATSAPP_TEST_NUMBERS', secret: 'whatsapp-test-numbers' }
]
var emailSecrets = [
  { env: 'EMAIL_MAILBOX', secret: 'email-mailbox' }
  { env: 'EMAIL_LINK_SECRET', secret: 'email-link-secret' }
  { env: 'EMAIL_TEST_RECIPIENTS', secret: 'email-test-recipients' }
  { env: 'ALERT_EMAILS', secret: 'alert-emails' }
]
var secretSettings = concat(
  coreSecrets,
  enabled.ai ? aiSecrets : [],
  enabled.whatsapp ? whatsappSecrets : [],
  enabled.email ? emailSecrets : []
)
// Only the migrations job gets the database owner's password
var migrateSecretSettings = [{ env: 'DB_ADMIN_PASSWORD', secret: 'db-owner-password' }]

module apps 'modules/container-apps.bicep' = if (deployApps) {
  name: 'container-apps'
  params: {
    location: location
    tags: tags
    names: names
    logsCustomerId: logs.properties.customerId
    logsSharedKey: logs.listKeys().primarySharedKey
    identityId: appIdentity.id
    identityClientId: appIdentity.properties.clientId
    registryServer: registry.properties.loginServer
    keyVaultUri: keyVault.properties.vaultUri
    appImage: appImage
    appSettings: appSettings
    secretSettings: secretSettings
    migrateSecretSettings: migrateSecretSettings
    fixedSettings: {
      APP_ENV: 'production'
      LOG_FORMAT: 'json'
      LOG_FILE: ''
      SERVE_FRONTEND: 'true'
      DB_HOST: postgres.properties.fullyQualifiedDomainName
      DB_PORT: '5432'
      DB_NAME: databaseName
      DB_USER: 'lq_app'
      DB_POOL_SIZE: '3' // B1ms allows about 50 connections in total
      DB_MAX_OVERFLOW: '2'
      KB_STORAGE: 'blob'
      KB_BLOB_ACCOUNT_URL: storage.properties.primaryEndpoints.blob
      KB_BLOB_CONTAINER: kbContainer
      KB_BLOB_MANAGED_IDENTITY_CLIENT_ID: appIdentity.properties.clientId
      GRAPH_AUTH_MODE: 'managed_identity'
      GRAPH_MANAGED_IDENTITY_CLIENT_ID: appIdentity.properties.clientId
      AZURE_CLIENT_ID: appIdentity.properties.clientId
    }
  }
  dependsOn: [acrPull, kvSecretsUser, kbWriter, redisUrlSecret, pgAllowAzure]
}

// ------------------------------------------------------------------ outputs
output apiUrl string = deployApps ? apps.outputs.apiUrl : ''
output apiAppName string = names.api
output workerAppName string = names.worker
output schedulerAppName string = names.scheduler
output migrateJobName string = names.migrate
output environmentName string = names.environment
output registryName string = registry.name
output registryLoginServer string = registry.properties.loginServer
output keyVaultName string = keyVault.name
output storageAccountName string = storage.name
output postgresServerName string = postgres.name
output postgresHost string = postgres.properties.fullyQualifiedDomainName
output postgresLocation string = postgresLocation
output postgresAdminLogin string = postgresAdminLogin
output backupContainer string = backupContainer
output databaseName string = databaseName
output redisName string = redis.name
output appIdentityClientId string = appIdentity.properties.clientId
output appIdentityPrincipalId string = appIdentity.properties.principalId // Exchange: New-ServicePrincipal -ObjectId
output appIdentityName string = appIdentity.name
output usesPlaceholderImage bool = empty(appImage)
