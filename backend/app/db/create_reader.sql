SELECT format('CREATE ROLE analyst_reader LOGIN PASSWORD %L', :'reader_password')
\gexec
SELECT format('CREATE ROLE analyst_history LOGIN PASSWORD %L', :'history_password')
\gexec
