using System.Collections.Immutable;
using System.ComponentModel;
using System.Reflection;
using OpenFeature;
using OpenFeature.Constant;
using OpenFeature.Model;
using OpenFeature.Providers.GOFeatureFlag;
using OpenFeature.Providers.GOFeatureFlag.Models;
using OpenFeature.Providers.Ofrep;
using OpenFeature.Providers.Ofrep.Configuration;
using Contrib = OpenFeature.Contrib.Providers.GOFeatureFlag;

namespace Driver;

internal static class Providers
{
    public static List<Provider> Known() =>
    [
        Of<OfrepProvider>("ofrep", "OpenFeature.Providers.Ofrep"),
        Of<GOFeatureFlagProvider>("goff", "OpenFeature.Providers.GOFeatureFlag"),
        Of<GOFeatureFlagProvider>("goff-inprocess", "OpenFeature.Providers.GOFeatureFlag"),
        Of<Contrib.GoFeatureFlagProvider>("goff-contrib", "OpenFeature.Contrib.GOFeatureFlag"),
    ];

    private static Provider Of<T>(string kind, string package)
    {
        return new Provider(kind, package, Version<T>(), new Library("OpenFeature", Version<Api>()));
    }

    private static string Version<T>() =>
        typeof(T).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()!.InformationalVersion.Split('+')[0];

    public static FeatureProvider Create(ClientConfig config)
    {
        var options = config.Options ?? new Options();
        TimeSpan? timeout = options.TimeoutMs is { } ms ? TimeSpan.FromMilliseconds(ms) : null;
        var collects = options.DisableDataCollection is not null || options.DataFlushIntervalMs is not null;
        switch (config.Kind)
        {
            case "ofrep":
                if (collects || options.PollIntervalMs is not null)
                {
                    throw ApiException.Bad("kind ofrep has the option timeoutMs only");
                }

                var ofrep = new OfrepOptions(config.RelayUrl);
                if (!string.IsNullOrEmpty(config.ApiKey))
                {
                    ofrep.Headers["Authorization"] = $"Bearer {config.ApiKey}";
                }

                if (timeout is { } limit)
                {
                    ofrep.Timeout = limit;
                }

                return new OfrepProvider(ofrep);
            case "goff" or "goff-inprocess":
                var inProcess = config.Kind == "goff-inprocess";
                if (!inProcess && options.PollIntervalMs is not null)
                {
                    throw ApiException.Bad("kind goff has no option pollIntervalMs");
                }

                var goff = new GOFeatureFlagProviderOptions
                {
                    Endpoint = config.RelayUrl,
                    ApiKey = config.ApiKey,
                    EvaluationType = inProcess ? EvaluationType.InProcess : EvaluationType.Remote,
                };
                if (timeout is { } wait)
                {
                    goff.Timeout = wait;
                }

                if (options.DisableDataCollection is { } disabled)
                {
                    goff.DisableDataCollection = disabled;
                }

                if (options.DataFlushIntervalMs is { } flush)
                {
                    goff.FlushIntervalMs = TimeSpan.FromMilliseconds(flush);
                }

                if (options.PollIntervalMs is { } poll)
                {
                    goff.FlagChangePollingIntervalMs = TimeSpan.FromMilliseconds(poll);
                }

                return new GOFeatureFlagProvider(goff);
            case "goff-contrib":
                if (collects || options.PollIntervalMs is not null)
                {
                    throw ApiException.Bad("kind goff-contrib has the option timeoutMs only");
                }

                var contrib = new Contrib.GoFeatureFlagProviderOptions { Endpoint = config.RelayUrl, ApiKey = config.ApiKey };
                if (timeout is { } bound)
                {
                    contrib.Timeout = bound;
                }

                return new Contrib.GoFeatureFlagProvider(contrib);
            default:
                throw ApiException.Bad($"unknown kind {config.Kind}");
        }
    }

    // the wire name of an error type, as the SDK declares it
    public static string? Code(ErrorType? type) =>
        type is null or ErrorType.None
            ? null
            : typeof(ErrorType).GetField(type.Value.ToString())?.GetCustomAttribute<DescriptionAttribute>()?.Description
              ?? type.Value.ToString();

    // the SDK has no way to list flag metadata, so the field that holds it is read
    public static object? Metadata(ImmutableMetadata? metadata)
    {
        var field = typeof(ImmutableMetadata).GetField("_metadata", BindingFlags.NonPublic | BindingFlags.Instance)
            ?? throw new InvalidOperationException("ImmutableMetadata has no field _metadata");
        return metadata is null || metadata.Count == 0 ? null : (ImmutableDictionary<string, object>?)field.GetValue(metadata);
    }
}

// Recorded passes everything through to a provider and keeps the exception of its start, which the SDK swallows.
internal sealed class Recorded(FeatureProvider inner) : FeatureProvider
{
    private readonly CancellationTokenSource _stopped = new();

    public Exception? Failure { get; private set; }

    public override Metadata? GetMetadata() => inner.GetMetadata();

    public override IImmutableList<Hook> GetProviderHooks() => inner.GetProviderHooks();

    public override void Track(
        string trackingEventName, EvaluationContext? evaluationContext = null,
        TrackingEventDetails? trackingEventDetails = null) =>
        inner.Track(trackingEventName, evaluationContext, trackingEventDetails);

    public override async Task InitializeAsync(EvaluationContext context, CancellationToken cancellationToken = default)
    {
        _ = ForwardEventsAsync();
        try
        {
            await inner.InitializeAsync(context, cancellationToken);
        }
        catch (Exception e)
        {
            Failure = e;
            throw;
        }
    }

    private async Task ForwardEventsAsync()
    {
        try
        {
            await foreach (var item in inner.GetEventChannel().Reader.ReadAllAsync(_stopped.Token))
            {
                await EventChannel.Writer.WriteAsync(item, _stopped.Token);
            }
        }
        catch (OperationCanceledException)
        {
            // the provider was shut down
        }
    }

    public override async Task ShutdownAsync(CancellationToken cancellationToken = default)
    {
        await inner.ShutdownAsync(cancellationToken);
        await _stopped.CancelAsync();
    }

    public override Task<ResolutionDetails<bool>> ResolveBooleanValueAsync(
        string flagKey, bool defaultValue, EvaluationContext? context = null, CancellationToken cancellationToken = default) =>
        inner.ResolveBooleanValueAsync(flagKey, defaultValue, context, cancellationToken);

    public override Task<ResolutionDetails<string>> ResolveStringValueAsync(
        string flagKey, string defaultValue, EvaluationContext? context = null, CancellationToken cancellationToken = default) =>
        inner.ResolveStringValueAsync(flagKey, defaultValue, context, cancellationToken);

    public override Task<ResolutionDetails<int>> ResolveIntegerValueAsync(
        string flagKey, int defaultValue, EvaluationContext? context = null, CancellationToken cancellationToken = default) =>
        inner.ResolveIntegerValueAsync(flagKey, defaultValue, context, cancellationToken);

    public override Task<ResolutionDetails<double>> ResolveDoubleValueAsync(
        string flagKey, double defaultValue, EvaluationContext? context = null, CancellationToken cancellationToken = default) =>
        inner.ResolveDoubleValueAsync(flagKey, defaultValue, context, cancellationToken);

    public override Task<ResolutionDetails<Value>> ResolveStructureValueAsync(
        string flagKey, Value defaultValue, EvaluationContext? context = null, CancellationToken cancellationToken = default) =>
        inner.ResolveStructureValueAsync(flagKey, defaultValue, context, cancellationToken);
}
