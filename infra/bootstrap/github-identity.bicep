// One-time setup, run by someone with Owner rights (scripts/azure_bootstrap.ps1 does it):
// the identity GitHub Actions uses to deploy, trusted only for this repository's
// "production" environment, with rights on this resource group only.
//
//   az deployment group create -g rg-lqa-prod -n lqa-github-identity \
//     -f infra/bootstrap/github-identity.bicep -p githubOwner=... githubRepo=... \
//     githubOwnerId=... githubRepoId=...

@description('GitHub organisation or user that owns the repository, e.g. Nectarglob-Technologies')
param githubOwner string

@description('Repository name, e.g. lead-qualification-system')
param githubRepo string

@description('Numeric ID of the owner. Organisations with ID-based OIDC subjects need it (with githubRepoId)')
param githubOwnerId string = ''

@description('Numeric ID of the repository')
param githubRepoId string = ''

@description('GitHub environment the deployments run in (it is where the approval is required)')
param githubEnvironment string = 'production'

param location string = resourceGroup().location
param identityName string = 'id-lqa-github'
param tags object = {
  project: 'lead-qualification'
  environment: 'production'
  managedBy: 'bicep'
}

var issuer = 'https://token.actions.githubusercontent.com'
var audiences = ['api://AzureADTokenExchange']
var classicSubject = 'repo:${githubOwner}/${githubRepo}:environment:${githubEnvironment}'
var idSubject = 'repo:${githubOwner}@${githubOwnerId}/${githubRepo}@${githubRepoId}:environment:${githubEnvironment}'
var useIds = !empty(githubOwnerId) && !empty(githubRepoId)

// Built-in roles
var contributor = 'b24988ac-6180-42a0-ab88-20f7382dd24c'
var rbacAdministrator = 'f58310d9-a9f6-439a-9e8d-f62e7b41a168'
// The only roles the deployment may hand out (to the app identity and the secrets admin)
var allowedRoles = [
  '7f951dda4ed34680a7ca43fe172d538d' // AcrPull
  '4633458b17de408ab8740445c86b69e6' // Key Vault Secrets User
  'b86a8fe444ce4948aee5eccb2c155cd7' // Key Vault Secrets Officer
  'ba92f5b42d11453da403e96b0029c9fe' // Storage Blob Data Contributor
]
var allowedList = join(allowedRoles, ', ')
var rbacCondition = '((!(ActionMatches{\'Microsoft.Authorization/roleAssignments/write\'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${allowedList}})) AND ((!(ActionMatches{\'Microsoft.Authorization/roleAssignments/delete\'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${allowedList}}))'

resource deployer 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
  tags: tags
}

// Both subject formats are trusted, so the login works whichever one GitHub sends.
resource classicCredential 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: deployer
  name: 'github-${githubEnvironment}'
  properties: {
    issuer: issuer
    subject: classicSubject
    audiences: audiences
  }
}

resource idCredential 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = if (useIds) {
  parent: deployer
  name: 'github-${githubEnvironment}-ids'
  properties: {
    issuer: issuer
    subject: idSubject
    audiences: audiences
  }
  dependsOn: [classicCredential] // credentials of one identity must be written one at a time
}

resource contributorRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resourceGroup().id, deployer.id, contributor)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', contributor)
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
    description: 'GitHub deployments of the Lead Qualification Agent'
  }
}

resource rbacRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resourceGroup().id, deployer.id, rbacAdministrator)
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', rbacAdministrator)
    principalId: deployer.properties.principalId
    principalType: 'ServicePrincipal'
    description: 'May only give AcrPull, Key Vault Secrets User/Officer and Storage Blob Data Contributor'
    condition: rbacCondition
    conditionVersion: '2.0'
  }
}

output clientId string = deployer.properties.clientId
output principalId string = deployer.properties.principalId
output tenantId string = deployer.properties.tenantId
output subjects array = useIds ? [classicSubject, idSubject] : [classicSubject]
