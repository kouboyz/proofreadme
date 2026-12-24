package sample;

import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.Step;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.infrastructure.item.database.JdbcBatchItemWriter;
import org.springframework.batch.infrastructure.item.database.builder.JdbcBatchItemWriterBuilder;
import org.springframework.batch.infrastructure.item.file.FlatFileItemReader;
import org.springframework.batch.infrastructure.item.file.builder.FlatFileItemReaderBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.io.ClassPathResource;
import javax.sql.DataSource;

@Configuration
public class ImportConfig {
    @Bean
    public Job load(JobRepository repo, Step importNames) {
        return new JobBuilder(repo).start(importNames).build();
    }

    @Bean
    public Step importNames(JobRepository repo, FlatFileItemReader<Name> csv,
                            Capitalize convert, JdbcBatchItemWriter<Name> database) {
        return new StepBuilder(repo).<Name, Name>chunk(3)
            .reader(csv).processor(convert).writer(database).build();
    }

    @Bean
    public FlatFileItemReader<Name> csv() {
        return new FlatFileItemReaderBuilder<Name>().name("names")
            .resource(new ClassPathResource("sample-data.csv")).delimited()
            .names("firstName", "lastName").targetType(Name.class).build();
    }

    @Bean
    public Capitalize convert() {
        return new Capitalize();
    }

    @Bean
    public JdbcBatchItemWriter<Name> database(DataSource source) {
        return new JdbcBatchItemWriterBuilder<Name>()
            .sql("INSERT INTO people (first_name, last_name) VALUES (:firstName, :lastName)")
            .dataSource(source).beanMapped().build();
    }
}
