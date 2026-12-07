// Container Apps environment, the three apps (API + web app, worker, scheduler) and the
// migrations job. All four run the same image; the start command picks the role.

param location string
param tags object
param names object
param logsCustomerId string
@secure()
param logsSharedKey string
param identityId string
param identityClientId string
param registryServer string
param keyVaultUri string

@description('Empty = Microsoft sample image (before the first app deployment)')
param appImage string
param appSettings object
param fixedSettings object

@description('[{ env, secret }]: environment variable <- Key Vault secret')
param secretSettings array
param migrateSecretSettings array

var placeholder = empty(appImage)
var placeholderImage = 'mcr.microsoft.com/k8se/quickstart:latest'
var image = placeholder ? placeholderImage : appImage
var celery = ['-A', 'app.jobs.celery_app:celery']

// ------------------------------------------------------------------ settings
var fixedEnv = [for item in items(fixedSettings): { name: item.key, value: string(item.value) }]
var reservedNames = concat(
  map(fixedEnv, e => e.name),
  map(concat(secretSettings, migrateSecretSettings), s => s.env),
  ['APP_PUBLIC_URL', 'EMAIL_PUBLIC_BASE_URL', 'DB_ADMIN_USER']
)
// Settings from the parameters file, minus anything Bicep sets itself or takes from Key Vault
var userEnv = map(
  filter(items(appSettings), i => !contains(reservedNames, i.key)),
  i => { name: i.key, value: string(i.value) }
)
var secretEnv = [for s in secretSettings: { name: s.env, secretRef: s.secret }]
var migrateSecretEnv = [for s in migrateSecretSettings: { name: s.env, secretRef: s.secret }]

var vaultSecrets = [
  for s in secretSettings: { name: s.secret, keyVaultUrl: '${keyVaultUri}secrets/${s.secret}', identity: identityId }
]
var migrateVaultSecrets = [
  for s in migrateSecretSettings: { name: s.secret, keyVaultUrl: '${keyVaultUri}secrets/${s.secret}', identity: identityId }
]

var publicUrl = 'https://${names.api}.${cae.properties.defaultDomain}'
var urlEnv = [
  { name: 'APP_PUBLIC_URL', value: publicUrl }
  { name: 'EMAIL_PUBLIC_BASE_URL', value: publicUrl }
]
var appEnv = placeholder ? [] : concat(fixedEnv, urlEnv, userEnv, secretEnv)
var appSecrets = placeholder ? [] : vaultSecrets
var registries = placeholder ? [] : [{ server: registryServer, identity: identityId }]
var migrateEnv = concat(appEnv, [{ name: 'DB_ADMIN_USER', value: 'lq_owner' }], migrateSecretEnv)
var migrateSecrets = concat(vaultSecrets, migrateVaultSecrets)
var workerArgs = concat(celery, ['worker', '--loglevel=INFO', '--pool=prefork', '--concurrency=2', '--hostname=lqa-worker@%h'])
var schedulerArgs = concat(celery, ['beat', '--loglevel=INFO', '--schedule=/tmp/celerybeat-schedule'])
var apiProbes = [
  {
    type: 'Startup'
    httpGet: { path: '/health/live', port: 8000 }
    initialDelaySeconds: 5
    periodSeconds: 5
    failureThreshold: 24
  }
  {
    type: 'Liveness'
    httpGet: { path: '/health/live', port: 8000 }
    periodSeconds: 30
    failureThreshold: 3
  }
  {
    type: 'Readiness'
    httpGet: { path: '/health/ready', port: 8000 }
    periodSeconds: 15
    failureThreshold: 3
  }
]
var userAssigned = {
  type: 'UserAssigned'
  userAssignedIdentities: { '${identityId}': {} }
}

// ------------------------------------------------------------------ environment
resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: names.environment
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logsCustomerId, sharedKey: logsSharedKey }
    }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    zoneRedundant: false
  }
}

// ------------------------------------------------------------------ API + web app
resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.api
  location: location
  tags: tags
  identity: userAssigned
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: placeholder ? 80 : 8000
        transport: 'auto'
        allowInsecure: false
      }
      registries: registries
      secrets: appSecrets
    }
    template: {
      containers: [
        {
          name: 'api'
          image: image
          env: appEnv
          resources: { cpu: json('0.5'), memory: '1Gi' }
          probes: placeholder ? [] : apiProbes
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 2
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '50' } } }]
      }
    }
  }
}

// ------------------------------------------------------------------ worker
resource worker 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.worker
  location: location
  tags: tags
  identity: userAssigned
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registries
      secrets: appSecrets
    }
    template: {
      containers: [
        {
          name: 'worker'
          image: image
          command: placeholder ? null : ['celery']
          args: placeholder ? null : workerArgs
          env: appEnv
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

// ------------------------------------------------------------------ scheduler (exactly one copy)
resource scheduler 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.scheduler
  location: location
  tags: tags
  identity: userAssigned
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registries
      secrets: appSecrets
    }
    template: {
      containers: [
        {
          name: 'scheduler'
          image: image
          command: placeholder ? null : ['celery']
          args: placeholder ? null : schedulerArgs
          env: appEnv
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

// ------------------------------------------------------------------ migrations job (run on demand)
resource migrate 'Microsoft.App/jobs@2024-03-01' = {
  name: names.migrate
  location: location
  tags: tags
  identity: userAssigned
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: registries
      secrets: placeholder ? [] : migrateSecrets
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: image
          command: placeholder ? null : ['python']
          args: placeholder ? null : ['scripts/migrate.py', 'upgrade']
          env: placeholder ? [] : migrateEnv
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
    }
  }
}

output apiUrl string = 'https://${api.properties.configuration.ingress.fqdn}'
output environmentDefaultDomain string = cae.properties.defaultDomain
output identityClientId string = identityClientId
