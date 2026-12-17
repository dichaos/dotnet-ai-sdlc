using System;
using System.Threading;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Serilog;
using Serilog.Events;
using Serilog.Sinks.Grafana.Loki;

namespace App.Observability.Logging;

/// <summary>
/// Centralizes Serilog and Grafana Loki stream label / structured-metadata configuration
/// across .NET APIs and background workers.
/// Required NuGet packages:
///   - Serilog.Extensions.Hosting
///   - Serilog.Settings.Configuration
///   - Serilog.Sinks.Console
///   - Serilog.Sinks.Grafana.Loki
/// </summary>
public static class LokiLoggerConfigurationExtensions
{
    private static int _selfLogEnabled;

    /// <summary>
    /// Low-cardinality stream labels are reserved for <c>app</c>, <c>service_name</c>,
    /// <c>environment</c>, and <c>level</c>; high-cardinality request/correlation attributes are
    /// attached as Loki 3.x structured metadata so LogQL queries filter directly without
    /// causing stream-cardinality explosion.
    /// </summary>
    public static readonly string[] StructuredMetadataProperties =
    {
        "SourceContext",
        "TraceId",
        "SpanId",
        "ConnectionId",
        "ErrorCategory",
        "RequestPath",
        "Method",
        "StatusCode",
        "TenantId",
        "UserId"
    };

    /// <summary>
    /// Registers Serilog with Console and Grafana Loki sinks on the host service collection.
    /// </summary>
    public static IServiceCollection AddPlatformLokiLogging(
        this IServiceCollection services,
        IConfiguration configuration,
        string serviceName,
        string? environmentName = null)
    {
        ArgumentNullException.ThrowIfNull(services);
        ArgumentNullException.ThrowIfNull(configuration);
        if (string.IsNullOrWhiteSpace(serviceName))
        {
            throw new ArgumentException("Service name is required.", nameof(serviceName));
        }

        services.AddSerilog((serviceProvider, loggerConfiguration) =>
            loggerConfiguration.ConfigurePlatformLokiLogging(
                configuration,
                serviceName,
                environmentName,
                serviceProvider));

        return services;
    }

    /// <summary>
    /// Configures a Serilog <see cref="LoggerConfiguration"/> with standardized Console and Grafana Loki sinks,
    /// <c>app</c>/<c>service_name</c> labels, structured metadata promotion, and noisy framework overrides.
    /// </summary>
    public static LoggerConfiguration ConfigurePlatformLokiLogging(
        this LoggerConfiguration loggerConfiguration,
        IConfiguration configuration,
        string serviceName,
        string? environmentName = null,
        IServiceProvider? services = null)
    {
        ArgumentNullException.ThrowIfNull(loggerConfiguration);
        ArgumentNullException.ThrowIfNull(configuration);
        if (string.IsNullOrWhiteSpace(serviceName))
        {
            throw new ArgumentException("Service name is required.", nameof(serviceName));
        }

        EnsureSelfLogEnabled();

        var resolvedEnvironment = !string.IsNullOrWhiteSpace(environmentName)
            ? environmentName
            : Environment.GetEnvironmentVariable("ASPNETCORE_ENVIRONMENT")
              ?? Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT")
              ?? "Production";

        loggerConfiguration
            .MinimumLevel.Information()
            .MinimumLevel.Override("Microsoft.AspNetCore", LogEventLevel.Warning)
            .MinimumLevel.Override("Microsoft.EntityFrameworkCore.Database.Command", LogEventLevel.Warning)
            .MinimumLevel.Override("System.Net.Http.HttpClient", LogEventLevel.Warning)
            .ReadFrom.Configuration(configuration);

        if (services is not null)
        {
            loggerConfiguration.ReadFrom.Services(services);
        }

        loggerConfiguration
            .Enrich.FromLogContext()
            .Enrich.WithProperty("app", serviceName)
            .Enrich.WithProperty("service_name", serviceName)
            .Enrich.WithProperty("environment", resolvedEnvironment)
            .WriteTo.Console();

        var lokiUrl = configuration["Logging:LokiUrl"] ?? Environment.GetEnvironmentVariable("LOKI_URL");
        if (!string.IsNullOrWhiteSpace(lokiUrl))
        {
            loggerConfiguration.WriteTo.GrafanaLoki(
                uri: lokiUrl,
                labels: new[]
                {
                    new LokiLabel { Key = "app", Value = serviceName },
                    new LokiLabel { Key = "service_name", Value = serviceName },
                    new LokiLabel { Key = "environment", Value = resolvedEnvironment }
                },
                propertiesAsStructuredMetadata: StructuredMetadataProperties,
                handleLogLevelAsLabel: true);
        }

        return loggerConfiguration;
    }

    private static void EnsureSelfLogEnabled()
    {
        // Surface Loki sink HTTP or serialization errors to container stderr instead of dropping silently.
        if (Interlocked.Exchange(ref _selfLogEnabled, 1) == 0)
        {
            Serilog.Debugging.SelfLog.Enable(Console.Error);
        }
    }
}
