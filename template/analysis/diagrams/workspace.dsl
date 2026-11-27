workspace "Architecture Landscape" "Starter Structurizr C4 workspace for architecture analysis." {

    model {
        analyst = person "Enterprise Architect" "Reviews evidence and authors architecture findings."
        upstream = softwareSystem "Upstream System of Record" "External data and identity provider." "External"
        platform = softwareSystem "Target Platform" "Primary enterprise platform under review." {
            webApp = container "Portal / UI" "User-facing application interface." "Web"
            apiService = container "Core API Service" "Domain logic and integration endpoints." "Service"
            dataStore = container "Primary Database" "Transactional persistence layer." "SQL"
        }

        analyst -> webApp "Inspects dashboards and configuration"
        webApp -> apiService "Calls HTTPS/JSON endpoints"
        apiService -> dataStore "Reads and writes domain state"
        apiService -> upstream "Synchronizes reference records"
    }

    views {
        systemContext platform "SystemContext" {
            include *
            autoLayout
        }

        container platform "Containers" {
            include *
            autoLayout
        }

        styles {
            element "External" {
                background #999999
                color #ffffff
            }
        }
    }

}
