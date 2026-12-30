using System.Text.Json;
using OpenFeature;
using OpenFeature.Constant;
using OpenFeature.Error;
using OpenFeature.Model;
using OpenFeature.Providers.Memory;

namespace Driver;

/// <summary>One SDK client with the events it has seen.</summary>
internal sealed class Instance
{
    private static long _domains;

    private readonly string _domain;
    private readonly string _kind;
    private readonly FeatureClient _client;
    private readonly List<Event> _events = [];
    private readonly Dictionary<ProviderEventTypes, OpenFeature.Model.EventHandlerDelegate> _handlers = [];
    private TaskCompletionSource _changed = new(TaskCreationOptions.RunContinuationsAsynchronously);

    private Instance(string domain, string kind)
    {
        _domain = domain;
        _kind = kind;
        _client = Api.Instance.GetClient(domain);
    }

    public static async Task<Instance> CreateAsync(string id, ClientConfig config)
    {
        var domain = $"{id}#{Interlocked.Increment(ref _domains)}";
        Recorded provider;
        try
        {
            provider = new Recorded(Providers.Create(config));
            await Api.Instance.SetProviderAsync(domain, provider).WaitAsync(TimeSpan.FromSeconds(30));
        }
        catch (Exception e) when (e is not ApiException)
        {
            throw Refused(e);
        }

        if (provider.Failure is { } failure)
        {
            await ReleaseAsync(domain);
            throw Refused(failure);
        }

        var instance = new Instance(domain, config.Kind);
        instance.Listen(ProviderEventTypes.ProviderReady, "ready");
        instance.Listen(ProviderEventTypes.ProviderConfigurationChanged, "configurationChanged");
        instance.Listen(ProviderEventTypes.ProviderError, "error");
        instance.Listen(ProviderEventTypes.ProviderStale, "stale");
        return instance;
    }

    private static ApiException Refused(Exception e) => new(
        422, (e is FeatureProviderException known ? Providers.Code(known.ErrorType) : null) ?? "GENERAL", e.Message, e.GetType().Name);

    private void Listen(ProviderEventTypes type, string name)
    {
        void Handler(ProviderEventPayload? payload)
        {
            lock (_events)
            {
                _events.Add(new Event(
                    _events.Count + 1, name, payload?.FlagsChanged, payload?.Message, Providers.Code(payload?.ErrorType)));
                _changed.SetResult();
                _changed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            }
        }

        _handlers[type] = Handler;
        _client.AddHandler(type, Handler);
    }

    // binding another provider to the domain makes the SDK shut the old one down
    private static Task ReleaseAsync(string domain) =>
        Api.Instance.SetProviderAsync(domain, new InMemoryProvider(new Dictionary<string, Flag>()));

    public Task CloseAsync()
    {
        foreach (var (type, handler) in _handlers)
        {
            _client.RemoveHandler(type, handler);
        }

        return ReleaseAsync(_domain);
    }

    public async Task<Events> WaitAsync(int after, int waitMs)
    {
        var timeout = Task.Delay(Math.Min(waitMs, 60_000));
        while (true)
        {
            Task changed;
            lock (_events)
            {
                if (_events.Count > after || timeout.IsCompleted)
                {
                    return new Events(_events.Skip(after).ToList(), _events.Count);
                }

                changed = _changed.Task;
            }

            await Task.WhenAny(changed, timeout);
        }
    }

    public async Task<Details> EvaluateAsync(Evaluation request)
    {
        var built = Context(request.Context);
        var key = request.FlagKey;
        var def = request.Default;
        try
        {
            return request.Type switch
            {
                "boolean" => Answer(await _client.GetBooleanDetailsAsync(key, def.GetBoolean(), built), v => v),
                "string" when def.ValueKind == JsonValueKind.String =>
                    Answer(await _client.GetStringDetailsAsync(key, def.GetString()!, built), v => v),
                "integer" => Answer(await _client.GetIntegerDetailsAsync(key, def.GetInt32(), built), v => v),
                "float" => Answer(await _client.GetDoubleDetailsAsync(key, def.GetDouble(), built), v => v),
                "object" => Answer(await _client.GetObjectDetailsAsync(key, ToValue(def), built), Plain),
                _ => throw ApiException.Bad($"unknown type {request.Type}, or default does not have it"),
            };
        }
        catch (Exception e) when (e is InvalidOperationException or FormatException)
        {
            throw ApiException.Bad($"default is not a {request.Type}");
        }
    }

    // the context as the caller sent it: a targetingKey of any type stays what it is, and the SDK judges it
    private static EvaluationContext Context(Dictionary<string, JsonElement>? sent)
    {
        var context = EvaluationContext.Builder();
        foreach (var (name, value) in sent ?? [])
        {
            context.Set(name, ToValue(value));
        }

        return context.Build();
    }

    public void RequireTracking()
    {
        if (_kind is not ("goff" or "goff-inprocess"))
        {
            throw new ApiException(501, "NOT_SUPPORTED", $"kind {_kind} does not support tracking", null);
        }
    }

    public void Track(Tracking request)
    {
        if (string.IsNullOrEmpty(request.Name))
        {
            throw ApiException.Bad("name is required");
        }

        var details = TrackingEventDetails.Builder();
        if (request.Details?.Value is { } amount)
        {
            details.SetValue(amount);
        }

        foreach (var (name, value) in request.Details?.Attributes ?? [])
        {
            details.Set(name, ToValue(value));
        }

        _client.Track(request.Name, Context(request.Context), details.Build());
    }

    private static Details Answer<T>(FlagEvaluationDetails<T> details, Func<T, object?> plain) => new(
        plain(details.Value), details.Variant, details.Reason, Providers.Code(details.ErrorType), details.ErrorMessage,
        Providers.Metadata(details.FlagMetadata));

    private static Value ToValue(JsonElement element) => element.ValueKind switch
    {
        JsonValueKind.True or JsonValueKind.False => new Value(element.GetBoolean()),
        JsonValueKind.String => new Value(element.GetString()!),
        JsonValueKind.Number => Number(element),
        JsonValueKind.Array => new Value(element.EnumerateArray().Select(ToValue).ToList()),
        JsonValueKind.Object => new Value(new Structure(
            element.EnumerateObject().ToDictionary(p => p.Name, p => ToValue(p.Value)))),
        _ => new Value(),
    };

    // the SDK holds an int or a double: a number that neither holds exactly is refused rather than rounded
    private static Value Number(JsonElement element)
    {
        if (element.TryGetInt32(out var n))
        {
            return new Value(n);
        }

        var whole = element.GetRawText().AsSpan().IndexOfAny('.', 'e', 'E') < 0;
        var number = element.GetDouble();
        return double.IsFinite(number) && (!whole || Math.Abs(number) < 9007199254740992d)
            ? new Value(number)
            : throw ApiException.Bad($"the SDK cannot take the number {element.GetRawText()} without changing it");
    }

    private static object? Plain(Value? value) => value switch
    {
        null => null,
        { IsStructure: true } => value.AsStructure!.AsDictionary().ToDictionary(p => p.Key, p => Plain(p.Value)),
        { IsList: true } => value.AsList!.Select(Plain).ToList(),
        _ => value.AsObject,
    };
}
