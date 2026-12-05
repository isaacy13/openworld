pluginManagement {
    repositories {
        google()
        mavenCentral()
        // The portal serves its own copy of the Kotlin and Android plugin markers, with
        // different bytes from Maven Central's. Asking it only for other groups gives each
        // marker one source, so the pins in gradle/verification-metadata.xml stay exact
        // and a slow Maven Central fails the build instead of switching files.
        gradlePluginPortal {
            content {
                excludeGroupByRegex("org\\.jetbrains\\.kotlin(\\..*)?")
                excludeGroupByRegex("com\\.android(\\..*)?")
            }
        }
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "OpenWorld"
include(":app")
